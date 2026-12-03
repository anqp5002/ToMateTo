"""Assistant transaction boundaries, owner checks, and bounded public context."""

import re
from dataclasses import dataclass, replace
from typing import Protocol

from sqlalchemy.orm import Session

from tomateto._stubs.clock import Clock
from tomateto._stubs.errors import (
    UNAUTHENTICATED,
    AuthorizationError,
    FieldError,
    IntegrationError,
    NotFoundError,
    ValidationError,
)
from tomateto._stubs.pagination import PageRequest
from tomateto._stubs.transaction import TransactionManager
from tomateto.business.assistant.post_draft import PostDraftData
from tomateto.business.discovery.geo import distance_meters
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.dataaccess.assistant.chat_repository import (
    AssistantConversationRepository,
    ClaimResult,
    PublicContextRow,
    ReplyResult,
    SessionSummary,
)
from tomateto.dataaccess.content.dish_repo import DishRepository
from tomateto.dataaccess.content.restaurant_repo import RestaurantRepository
from tomateto.dataaccess.discovery.page import RepositoryPage
from tomateto.dataaccess.discovery.search_repository import NearbyCandidate
from tomateto.domain.assistant.chat import ChatMessage
from tomateto.domain.enum.write_action import WriteAction
from tomateto.domain.value.principal import Principal
from tomateto.domain.value.resource_ref import ResourceRef
from tomateto.integration.ai_adapter import (
    AiCompletion,
    AiProvider,
    HistoryMessage,
    PromptContext,
    PublicPost,
)

_PRIVATE_DATA = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|\bBearer\s+\S+|"
    r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
    re.I,
)
_COORDINATES = re.compile(
    r"(?<![\w.])[-+]?\d{1,3}(?:\.\d+)?\s*[,;/]\s*"
    r"[-+]?\d{1,3}(?:\.\d+)?(?![\w.])"
    r"|(?<![\w.])[-+]?\d{1,3}\.\d+\s+[-+]?\d{1,3}\.\d+(?![\w.])"
    r"|\b(?:lat(?:itude)?|lon(?:gitude)?|lng)\s*[:=]\s*"
    r"[-+]?\d{1,3}(?:\.\d+)?\b"
    r"|(?<!\w)\d{1,3}\s*°\s*\d{1,2}(?:[′']\s*\d{1,2}(?:\.\d+)?[″\"]?)?"
    r"(?:\s*[NSEW]\b)?",
    re.I,
)
_AI_UNAVAILABLE = "Trợ lý đang bận. Vui lòng thử lại sau."
_RESOURCE_MISSING = "Nội dung này không còn khả dụng."
_MAX_REFERENCES = 20
_BIGINT_MAX = 2**63 - 1


def _sanitized(value: str) -> str:
    return _COORDINATES.sub("[đã ẩn vị trí]", _PRIVATE_DATA.sub("[đã ẩn]", value))


def _reference_ids(ids: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(dict.fromkeys(i for i in ids if 0 < i <= _BIGINT_MAX))[:_MAX_REFERENCES]


class NearbyReader(Protocol):
    def find_nearby(
        self, latitude: float, longitude: float, radius_meters: int = 5000
    ) -> list[NearbyCandidate]: ...


@dataclass(frozen=True)
class AssistantReplyData:
    session_id: int
    message: ChatMessage


@dataclass(frozen=True)
class AssistantReferences:
    posts: list[PublicContextRow]
    dishes: dict[int, str]
    restaurants: dict[int, str]

    def render(self) -> str:
        """Use current database labels and join dishes to places only through real posts."""
        suggestions: list[str] = []
        shown_dishes: set[int] = set()
        shown_restaurants: set[int] = set()
        for post in self.posts:
            dish = _sanitized(post.dish_name)
            restaurant = _sanitized(post.restaurant_name) if post.restaurant_name else None
            suggestions.append(f"{dish} tại {restaurant}" if restaurant else dish)
            shown_dishes.add(post.dish_id)
            if post.restaurant_id is not None:
                shown_restaurants.add(post.restaurant_id)
        suggestions.extend(
            _sanitized(name) for dish_id, name in self.dishes.items() if dish_id not in shown_dishes
        )
        places = [
            _sanitized(name)
            for place_id, name in self.restaurants.items()
            if place_id not in shown_restaurants
        ]
        parts = []
        if suggestions:
            parts.append("Bạn có thể tham khảo món " + "; ".join(dict.fromkeys(suggestions)) + ".")
        if places:
            parts.append("Quán gợi ý: " + "; ".join(dict.fromkeys(places)) + ".")
        return " ".join(parts)


class AssistantService:
    def __init__(
        self,
        session: Session,
        clock: Clock,
        adapter: AiProvider,
        policy: WriteAuthorizationPolicy,
        *,
        nearby_reader: NearbyReader,
        excluded_user_ids: frozenset[int],
        default_location: tuple[float, float] | None = None,
    ) -> None:
        self.transaction = TransactionManager(session)
        self.excluded_user_ids = excluded_user_ids
        self.clock = clock
        self.adapter = adapter
        self.policy = policy
        self.repo = AssistantConversationRepository(session, clock)
        self.dishes = DishRepository(session)
        self.restaurants = RestaurantRepository(session)
        self.nearby_reader = nearby_reader
        self.default_location = default_location

    @staticmethod
    def _user(principal: Principal | None) -> Principal:
        if principal is None:
            raise AuthorizationError("Cần đăng nhập.", code=UNAUTHENTICATED)
        return principal

    def ask(
        self,
        message: str,
        session_id: int | None,
        principal: Principal | None,
        location: tuple[float, float] | None = None,
    ) -> AssistantReplyData:
        user = self._user(principal)
        self.policy.authorize_write(user, WriteAction.ASSISTANT, ResourceRef(owner_id=user.user_id))
        question = message.strip()
        if not question or len(question) > 2000:
            raise ValidationError("Dữ liệu không hợp lệ.")
        # Never forward obvious credentials or personal email to an external model.
        if _PRIVATE_DATA.search(question):
            raise ValidationError(
                message="Vui lòng không gửi email hoặc thông tin đăng nhập cho trợ lý."
            )
        # A location typed into free text must not be persisted or sent to the provider.
        # This is a best-effort filter, not a guarantee for all free-form private data.
        question = _COORDINATES.sub("[đã ẩn vị trí]", question)

        def prepare() -> tuple[int, ClaimResult]:
            conversation = (
                self.repo.create_session(user.user_id)
                if session_id is None
                else self.repo.find_session(session_id, user.user_id)
            )
            if conversation is None:
                raise NotFoundError("Không tìm thấy phiên hoặc tin nhắn.")
            row = self.repo.save_message(
                ChatMessage(session_id=conversation.id, role="user", content=question, status="OK"),
                user.user_id,
            )
            return conversation.id, self.repo.claim_reply(
                row.id, user.user_id, self.clock.now(), 30
            )

        effective_location = self._location(location)
        sid, claim = self.transaction.run(prepare)
        return self._finish(sid, question, user, claim, effective_location)

    def retry(self, reply_id: int, principal: Principal | None) -> AssistantReplyData:
        user = self._user(principal)
        self.policy.authorize_write(user, WriteAction.ASSISTANT, ResourceRef(owner_id=user.user_id))

        def prepare() -> tuple[int, str, ClaimResult]:
            reply = self.repo.find_message(reply_id, user.user_id)
            if reply is None or reply.role != "assistant" or reply.reply_to_id is None:
                raise NotFoundError("Không tìm thấy phiên hoặc tin nhắn.")
            question = self.repo.find_message(reply.reply_to_id, user.user_id)
            if (
                question is None
                or question.role != "user"
                or question.session_id != reply.session_id
            ):
                raise NotFoundError("Không tìm thấy phiên hoặc tin nhắn.")
            return (
                reply.session_id,
                question.content,
                self.repo.claim_reply(question.id, user.user_id, self.clock.now(), 30),
            )

        sid, question, claim = self.transaction.run(prepare)
        return self._finish(sid, question, user, claim, self._location(None))

    def list_sessions(
        self, principal: Principal | None, page: PageRequest
    ) -> RepositoryPage[SessionSummary]:
        user = self._user(principal)
        return self.transaction.run(lambda: self.repo.list_sessions(user.user_id, page))

    def history(
        self, session_id: int | None, principal: Principal | None, page: PageRequest
    ) -> RepositoryPage[ChatMessage]:
        user = self._user(principal)

        def read() -> RepositoryPage[ChatMessage]:
            sid = session_id
            if sid is None:
                sessions = self.repo.list_sessions(user.user_id, PageRequest(first=1)).items
                if not sessions:
                    return RepositoryPage([], False)
                sid = sessions[0].id
            if self.repo.find_session(sid, user.user_id) is None:
                raise NotFoundError("Không tìm thấy phiên hoặc tin nhắn.")
            return self.repo.list_messages(sid, user.user_id, page)

        return self.transaction.run(read)

    def create_post_draft(self, message_id: int, principal: Principal | None) -> PostDraftData:
        """Read and recheck a draft without creating a post or consuming a media ticket."""
        user = self._user(principal)

        def read() -> PostDraftData:
            message = self.repo.find_message(message_id, user.user_id)
            if message is None:
                owner = self.repo.find_message_owner(message_id)
                if owner is not None and owner != user.user_id:
                    note = "Bạn không có quyền thực hiện thao tác này."
                    raise AuthorizationError(
                        note, field_errors=(FieldError("messageId", "OWNER_REQUIRED", note),)
                    )
            if (
                message is None
                or message.role != "assistant"
                or message.status not in {"OK", "FALLBACK"}
            ):
                raise self._draft_missing()
            draft = self._validated_draft(message.post_draft)
            if draft is None:
                raise self._draft_missing()
            return draft

        return self.transaction.run(read)

    @staticmethod
    def _draft_missing() -> NotFoundError:
        return NotFoundError(
            _RESOURCE_MISSING,
            field_errors=(FieldError("messageId", "RESOURCE_MISSING", _RESOURCE_MISSING),),
        )

    def _validated_draft(self, payload: dict[str, object] | None) -> PostDraftData | None:
        draft = PostDraftData.from_payload(payload, _sanitized)
        if draft is None:
            return None
        try:
            dish = self.dishes.find_by_name_normalized(draft.dish_name)
            restaurant = (
                self.restaurants.find_by_name_normalized(draft.restaurant_name)
                if draft.restaurant_name is not None
                else None
            )
        except ValueError:
            # An ambiguous restaurant name is insufficient to identify a saved reference.
            return None
        if dish is None or (draft.restaurant_name is not None and restaurant is None):
            return None
        return replace(
            draft,
            dish_name=_sanitized(dish.name),
            restaurant_name=_sanitized(restaurant.name) if restaurant is not None else None,
        )

    def _location(self, location: tuple[float, float] | None) -> tuple[float, float] | None:
        effective = location if location is not None else self.default_location
        if effective is not None and not (
            -90 <= effective[0] <= 90 and -180 <= effective[1] <= 180
        ):
            raise ValidationError("Dữ liệu không hợp lệ.")
        return effective

    def _public_context(
        self, question: str, user_id: int, location: tuple[float, float] | None = None
    ) -> PromptContext:
        if location is None:
            rows = self.repo.list_public_context(
                user_id, 10, excluded_user_ids=self.excluded_user_ids
            )
        else:
            lat, lon = location
            restaurant_ids = {
                candidate.restaurant_id
                for candidate in self.nearby_reader.find_nearby(lat, lon)
                if distance_meters(lat, lon, candidate.latitude, candidate.longitude) <= 5000
            }
            rows = self.repo.list_public_context(
                user_id, 10, restaurant_ids, excluded_user_ids=self.excluded_user_ids
            )
        posts = tuple(
            PublicPost(
                row.post_id,
                row.dish_id,
                _sanitized(row.dish_name),
                _sanitized(row.caption)[:200],
                row.restaurant_id,
                _sanitized(row.restaurant_name) if row.restaurant_name else None,
            )
            for row in rows
        )
        return PromptContext(_sanitized(question), posts)

    def _finish(
        self,
        sid: int,
        question: str,
        user: Principal,
        claim: ClaimResult,
        location: tuple[float, float] | None = None,
    ) -> AssistantReplyData:
        if claim.state != "CLAIMED":
            return AssistantReplyData(sid, claim.current_reply)
        context = self.transaction.run(
            lambda: self._prompt_context(sid, question, user.user_id, claim.reply_id, location)
        )
        unavailable = False
        try:
            candidate = self.adapter.complete(context)
            if not candidate.content.strip():
                raise IntegrationError(_AI_UNAVAILABLE)
            result = self.transaction.run(lambda: self._validated(candidate, user.user_id))
        except IntegrationError:
            unavailable = True
            result = self.transaction.run(lambda: self._fallback(context, user.user_id))
        committed = self.transaction.run(
            lambda: self.repo.complete_reply(
                claim.reply_id, user.user_id, claim.processing_version, result, self.clock.now()
            )
        )
        current = self.transaction.run(lambda: self.repo.find_message(claim.reply_id, user.user_id))
        if current is None:
            raise NotFoundError("Không tìm thấy phiên hoặc tin nhắn.")
        if unavailable and committed:
            raise IntegrationError(
                _AI_UNAVAILABLE,
                field_errors=(FieldError("message", "AI_UNAVAILABLE", _AI_UNAVAILABLE),),
            )
        return AssistantReplyData(sid, current)

    def _prompt_context(
        self,
        session_id: int,
        question: str,
        user_id: int,
        reply_id: int,
        location: tuple[float, float] | None = None,
    ) -> PromptContext:
        context = self._public_context(question, user_id, location)
        rows = self.repo.list_history_before(reply_id, session_id, user_id, 10)
        history = tuple(
            HistoryMessage(row.role, _sanitized(row.content)[:2000]) for row in reversed(rows)
        )
        return PromptContext(context.question, context.posts, history)

    def _validated(
        self,
        candidate: AiCompletion,
        user_id: int,
    ) -> ReplyResult:
        references = AssistantReferences(
            self._visible_posts(_reference_ids(candidate.post_ids), user_id),
            self.repo.referenced_dish_names(_reference_ids(candidate.dish_ids)),
            self.repo.referenced_restaurant_names(_reference_ids(candidate.restaurant_ids)),
        )
        answer = references.render()
        if not answer:
            raise IntegrationError(_AI_UNAVAILABLE)
        draft = self._validated_draft(candidate.draft)
        return ReplyResult("OK", answer, draft.to_payload() if draft is not None else None)

    def _visible_posts(self, ids: tuple[int, ...], user_id: int) -> list[PublicContextRow]:
        if not ids:
            return []
        return self.repo.list_public_context(
            user_id, len(ids), excluded_user_ids=self.excluded_user_ids, post_ids=ids
        )

    def _fallback(self, context: PromptContext, user_id: int) -> ReplyResult:
        posts = self._visible_posts(tuple(post.post_id for post in context.posts), user_id)
        if not posts:
            return ReplyResult("FAILED", "")
        return ReplyResult("FALLBACK", AssistantReferences(posts[:1], {}, {}).render())
