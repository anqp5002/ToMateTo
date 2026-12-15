"""Owner-scoped conversation persistence and retry compare-and-set operations.

The caller owns the transaction and commits a claim before contacting the AI provider.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import delete, exists, func, select, text, update
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import NotFoundError, ValidationError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.dataaccess.cursor import AssistantCursorCodec
from tomateto.services.discovery.dataaccess.page import RepositoryPage
from tomateto.services.discovery.domain.chat import ChatMessage, ChatSession


@dataclass(frozen=True)
class ReplyResult:
    status: str
    content: str
    post_draft: dict[str, object] | None = None


@dataclass(frozen=True)
class ClaimResult:
    state: Literal["CLAIMED", "BUSY", "COMPLETED"]
    reply_id: int
    processing_version: int
    current_reply: ChatMessage

    @classmethod
    def from_reply(
        cls, state: Literal["CLAIMED", "BUSY", "COMPLETED"], reply: ChatMessage
    ) -> "ClaimResult":
        return cls(state, reply.id, reply.processing_version, reply)


@dataclass(frozen=True)
class SessionSummary:
    id: int
    created_at: datetime
    last_message_at: datetime | None


@dataclass(frozen=True)
class PublicContextRow:
    post_id: int
    dish_id: int
    dish_name: str
    caption: str
    restaurant_id: int | None
    restaurant_name: str | None


@dataclass(frozen=True)
class HistoryContextRow:
    role: str
    content: str


def _require_aware(now: datetime) -> None:
    if now.utcoffset() is None:
        raise ValidationError(message="Thời điểm xử lý trợ lý phải có múi giờ.")


class AssistantConversationRepository:
    def __init__(self, session: Session, clock: Clock | None = None) -> None:
        self._session = session
        self._codec = AssistantCursorCodec()
        self._clock = clock or Clock()

    def create_session(self, user_id: int) -> ChatSession:
        conversation = ChatSession(user_id=user_id, context_json={})
        self._session.add(conversation)
        self._session.flush()
        return conversation

    def find_session(self, session_id: int, owner_id: int) -> ChatSession | None:
        return self._session.scalar(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == owner_id,
            )
        )

    def list_public_context(
        self,
        viewer_id: int,
        limit: int,
        restaurant_ids: set[int] | None = None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> list[PublicContextRow]:
        """Read visible posts for prompt assembly; caller controls the transaction."""
        rows = self._session.execute(
            text("""
                SELECT sd.post_id AS id, sd.dish_id, sd.dish_name,
                       coalesce(sd.caption, '') AS caption,
                       sd.restaurant_id, sd.restaurant_name
                FROM search_documents sd
                WHERE NOT sd.is_hidden
                  AND sd.author_id <> ALL(CAST(:excluded AS bigint[]))
                  AND (NOT :restrict_restaurants OR
                       sd.restaurant_id = ANY(CAST(:restaurant_ids AS bigint[])))
                ORDER BY sd.created_at DESC, sd.post_id DESC LIMIT :limit
            """),
            {
                "excluded": list(excluded_user_ids),
                "limit": limit,
                "restrict_restaurants": restaurant_ids is not None,
                "restaurant_ids": sorted(restaurant_ids or ()),
            },
        ).mappings()
        return [
            PublicContextRow(
                int(row["id"]),
                int(row["dish_id"]),
                str(row["dish_name"]),
                str(row["caption"]),
                int(row["restaurant_id"]) if row["restaurant_id"] is not None else None,
                str(row["restaurant_name"]) if row["restaurant_name"] is not None else None,
            )
            for row in rows
        ]

    def referenced_dish_names(self, ids: tuple[int, ...]) -> dict[int, str]:
        if not ids:
            return {}
        rows = self._session.execute(
            text("SELECT id, name FROM rm_dishes WHERE id = ANY(:ids) ORDER BY id"),
            {"ids": list(ids)},
        )
        return {row.id: row.name for row in rows}

    def referenced_restaurant_names(self, ids: tuple[int, ...]) -> dict[int, str]:
        if not ids:
            return {}
        rows = self._session.execute(
            text("SELECT id, name FROM rm_restaurants WHERE id = ANY(:ids) ORDER BY id"),
            {"ids": list(ids)},
        )
        return {row.id: row.name for row in rows}

    def draft_labels(self, dish: str, restaurant: str | None) -> tuple[str, str | None] | None:
        """Resolve each name uniquely in Discovery's local projections."""
        rows = self._session.execute(
            text(r"""
                SELECT d.name AS dish, r.name AS restaurant
                FROM rm_dishes d LEFT JOIN rm_restaurants r
                  ON r.name_normalized = lower(public.unaccent(
                    btrim(regexp_replace(normalize(:restaurant, NFC), '[[:space:]]+', ' ', 'g'))
                  ))
                WHERE d.name_normalized = lower(public.unaccent(
                    btrim(regexp_replace(normalize(:dish, NFC), '[[:space:]]+', ' ', 'g'))
                ))
                LIMIT 2
            """),
            {"dish": dish, "restaurant": restaurant},
        ).all()
        if len(rows) != 1 or (restaurant is not None and rows[0].restaurant is None):
            return None
        return rows[0].dish, rows[0].restaurant

    def list_history_before(
        self, reply_id: int, session_id: int, owner_id: int, limit: int
    ) -> list[HistoryContextRow]:
        """Return completed messages before this question, scoped to the session owner."""
        rows = self._session.execute(
            text("""
                WITH anchor AS (
                    SELECT q.created_at, q.id
                    FROM chat_messages reply
                    JOIN chat_messages q ON q.id=reply.reply_to_id
                    JOIN chat_sessions s ON s.id=q.session_id
                    WHERE reply.id=:reply_id AND q.session_id=:session_id
                      AND reply.session_id=q.session_id AND s.user_id=:user_id
                      AND q.role='user' AND reply.role='assistant'
                )
                SELECT m.role, m.content FROM chat_messages m
                JOIN anchor a ON (m.created_at,m.id)<(a.created_at,a.id)
                WHERE m.session_id=:session_id AND m.status IN ('OK','FALLBACK')
                ORDER BY m.created_at DESC,m.id DESC LIMIT :limit
            """),
            {"reply_id": reply_id, "session_id": session_id, "user_id": owner_id, "limit": limit},
        ).all()
        return [HistoryContextRow(str(row.role), str(row.content)) for row in rows]

    def list_sessions(self, owner_id: int, page: PageRequest) -> RepositoryPage[SessionSummary]:
        scope = f"assistant-sessions:{owner_id}"
        query = select(ChatSession.id, ChatSession.created_at).where(
            ChatSession.user_id == owner_id
        )
        if page.after is not None:
            key = self._codec.decode(page.after, scope=scope)
            query = query.where(
                (ChatSession.created_at < key.created_at)
                | ((ChatSession.created_at == key.created_at) & (ChatSession.id < key.id))
            )
        sessions = (
            query.order_by(ChatSession.created_at.desc(), ChatSession.id.desc())
            .limit(page.first + 1)
            .cte("session_page")
        )
        last_messages = (
            select(
                ChatMessage.session_id, func.max(ChatMessage.created_at).label("last_message_at")
            )
            .join(sessions, ChatMessage.session_id == sessions.c.id)
            .group_by(ChatMessage.session_id)
            .subquery()
        )
        rows = self._session.execute(
            select(sessions.c.id, sessions.c.created_at, last_messages.c.last_message_at)
            .outerjoin(last_messages, last_messages.c.session_id == sessions.c.id)
            .order_by(sessions.c.created_at.desc(), sessions.c.id.desc())
        )
        return RepositoryPage.from_rows(
            [SessionSummary(*row) for row in rows],
            page,
            lambda item: self._codec.encode(item.created_at, item.id, scope=scope),
        )

    def save_message(self, message: ChatMessage, owner_id: int) -> ChatMessage:
        """Save a user question. Assistant replies use claim_reply and complete_reply."""
        if message.role != "user":
            raise ValidationError(message="Phản hồi trợ lý phải đi qua luồng xử lý phiên bản.")
        if (
            self._session.scalar(
                select(ChatSession.id).where(
                    ChatSession.id == message.session_id, ChatSession.user_id == owner_id
                )
            )
            is None
        ):
            raise NotFoundError("Không tìm thấy phiên.")
        self._session.add(message)
        self._session.flush()
        return message

    def find_message(self, message_id: int, owner_id: int) -> ChatMessage | None:
        return self._session.scalar(
            select(ChatMessage)
            .join(ChatSession)
            .where(
                ChatMessage.id == message_id,
                ChatSession.user_id == owner_id,
            )
            .execution_options(populate_existing=True)
        )

    def find_message_owner(self, message_id: int) -> int | None:
        """Distinguish missing from forbidden without loading another user's message."""
        return self._session.scalar(
            select(ChatSession.user_id)
            .join(ChatMessage, ChatMessage.session_id == ChatSession.id)
            .where(ChatMessage.id == message_id)
        )

    def list_messages(
        self, session_id: int, owner_id: int, page: PageRequest
    ) -> RepositoryPage[ChatMessage]:
        scope = f"assistant-history:{owner_id}:{session_id}"
        query = (
            select(ChatMessage)
            .join(ChatSession)
            .where(
                ChatMessage.session_id == session_id,
                ChatSession.user_id == owner_id,
            )
        )
        if page.after is not None:
            key = self._codec.decode(page.after, scope=scope)
            query = query.where(
                (ChatMessage.created_at < key.created_at)
                | ((ChatMessage.created_at == key.created_at) & (ChatMessage.id < key.id))
            )
        rows = list(
            self._session.scalars(
                query.order_by(
                    ChatMessage.created_at.desc(),
                    ChatMessage.id.desc(),
                ).limit(page.first + 1)
            )
        )
        return RepositoryPage.from_rows(
            rows,
            page,
            lambda item: self._codec.encode(item.created_at, item.id, scope=scope),
        )

    def claim_reply(
        self, user_message_id: int, owner_id: int, now: datetime, lease_seconds: int
    ) -> ClaimResult:
        """Refresh time after locking so lock waits cannot revive an expired lease."""
        _require_aware(now)
        if lease_seconds <= 0 or lease_seconds > 30:
            raise ValidationError(message="Thời hạn xử lý trợ lý không hợp lệ.")
        question = self._session.scalar(
            select(ChatMessage)
            .join(ChatSession)
            .where(
                ChatMessage.id == user_message_id,
                ChatMessage.role == "user",
                ChatSession.user_id == owner_id,
            )
            .with_for_update(of=ChatMessage)
        )
        if question is None:
            raise ValidationError(message="Không xác định được câu hỏi của phiên.")
        reply = self._session.scalar(
            select(ChatMessage)
            .where(
                ChatMessage.reply_to_id == user_message_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        now = max(now, self._clock.now())
        if reply is None:
            reply = ChatMessage(
                session_id=question.session_id,
                reply_to_id=question.id,
                role="assistant",
                content="",
                status="PENDING",
                processing_version=1,
                processing_expires_at=now + timedelta(seconds=lease_seconds),
            )
            self._session.add(reply)
            self._session.flush()
            return ClaimResult.from_reply("CLAIMED", reply)
        if reply.status in {"OK", "FALLBACK"}:
            return ClaimResult.from_reply("COMPLETED", reply)
        if (
            reply.status == "PENDING"
            and reply.processing_expires_at is not None
            and reply.processing_expires_at > now
        ):
            return ClaimResult.from_reply("BUSY", reply)
        reply.processing_version += 1
        reply.processing_expires_at = now + timedelta(seconds=lease_seconds)
        reply.status = "PENDING"
        reply.content = ""
        reply.post_draft = None
        reply.updated_at = now
        self._session.flush()
        return ClaimResult.from_reply("CLAIMED", reply)

    def complete_reply(
        self,
        reply_id: int,
        owner_id: int,
        processing_version: int,
        result: ReplyResult,
        now: datetime,
    ) -> bool:
        _require_aware(now)
        if result.status not in {"OK", "FAILED", "FALLBACK"}:
            raise ValidationError(message="Trạng thái phản hồi không hợp lệ.")
        locked = self._session.scalar(
            select(ChatMessage.id)
            .join(ChatSession)
            .where(
                ChatMessage.id == reply_id,
                ChatSession.user_id == owner_id,
            )
            .with_for_update(of=ChatMessage)
        )
        if locked is None:
            return False
        now = max(now, self._clock.now())
        owner = exists(
            select(ChatSession.id).where(
                ChatSession.id == ChatMessage.session_id,
                ChatSession.user_id == owner_id,
            )
        )
        changed = self._session.scalar(
            update(ChatMessage)
            .where(
                ChatMessage.id == reply_id,
                ChatMessage.role == "assistant",
                owner,
                ChatMessage.processing_version == processing_version,
                ChatMessage.status == "PENDING",
                ChatMessage.processing_expires_at > now,
            )
            .values(
                status=result.status,
                content=result.content,
                post_draft=result.post_draft,
                processing_expires_at=None,
                updated_at=now,
            )
            .returning(ChatMessage.id)
        )
        return changed is not None

    def delete_session(self, session_id: int, owner_id: int) -> bool:
        """Internal retention primitive; no public delete-session API is added."""
        conversation = self._session.scalar(
            select(ChatSession)
            .where(
                ChatSession.id == session_id,
                ChatSession.user_id == owner_id,
            )
            .with_for_update()
        )
        if conversation is None:
            return False
        self._session.execute(
            delete(ChatMessage).where(
                ChatMessage.session_id == session_id,
                ChatMessage.role == "assistant",
            )
        )
        self._session.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        self._session.delete(conversation)
        self._session.flush()
        return True
