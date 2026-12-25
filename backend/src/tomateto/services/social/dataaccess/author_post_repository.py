"""`author_post_repository` — read/write Social's `author_posts` read model."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tomateto.service_kit.pagination import (
    StubCursorCodec as CursorCodec,
)
from tomateto.service_kit.pagination import (
    StubPageRequest as PageRequest,
)
from tomateto.services.social.domain.author_post import AuthorPost
from tomateto.services.social.domain.collection_item import CollectionItem
from tomateto.services.social.domain.like import Like
from tomateto.services.social.domain.report import Report


@dataclass(frozen=True, slots=True)
class AuthorPostPage:
    """One keyset page of visible `post_id`s authored by a user."""

    post_ids: list[int]
    end_cursor: str | None
    has_next_page: bool


class AuthorPostRepository:
    """Read/write repository for Social's `author_posts` projection table."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(
        self,
        *,
        post_id: int,
        author_id: int,
        dish_id: int,
        dish_name: str,
        caption: str | None,
        first_image_url: str | None,
        is_hidden: bool,
        created_at: datetime,
        updated_at: datetime | None = None,
    ) -> None:
        """Insert or update an `author_posts` row from Content lifecycle events."""
        values: dict[str, object] = {
            "post_id": post_id,
            "author_id": author_id,
            "dish_id": dish_id,
            "dish_name": dish_name,
            "caption": caption,
            "first_image_url": first_image_url,
            "is_hidden": is_hidden,
            "created_at": created_at,
        }
        if updated_at is not None:
            values["updated_at"] = updated_at
        stmt = insert(AuthorPost).values(**values)
        set_cols: dict[str, object] = {
            "author_id": stmt.excluded.author_id,
            "dish_id": stmt.excluded.dish_id,
            "dish_name": stmt.excluded.dish_name,
            "caption": stmt.excluded.caption,
            "first_image_url": stmt.excluded.first_image_url,
            "is_hidden": stmt.excluded.is_hidden,
            "created_at": stmt.excluded.created_at,
            "updated_at": updated_at if updated_at is not None else func.now(),
        }
        self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[AuthorPost.post_id],
                set_=set_cols,
                where=AuthorPost.updated_at < stmt.excluded.updated_at if updated_at else None,
            )
        )

    def delete_post(self, post_id: int) -> None:
        """Remove a deleted post from `author_posts` and clean up Social references."""
        self._session.execute(delete(AuthorPost).where(AuthorPost.post_id == post_id))
        self._session.execute(delete(Like).where(Like.post_id == post_id))
        self._session.execute(delete(CollectionItem).where(CollectionItem.post_id == post_id))
        self._session.execute(update(Report).where(Report.post_id == post_id).values(post_id=None))

    def find_visible(
        self,
        post_id: int,
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> AuthorPost | None:
        """Return visible `AuthorPost` if not hidden and author is not excluded."""
        stmt = select(AuthorPost).where(
            AuthorPost.post_id == post_id,
            AuthorPost.is_hidden.is_(False),
        )
        if excluded_user_ids:
            stmt = stmt.where(AuthorPost.author_id.not_in(list(excluded_user_ids)))
        return self._session.scalar(stmt)

    def read_visible(
        self,
        post_ids: Sequence[int],
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> dict[int, AuthorPost]:
        """Batch-load visible `AuthorPost` rows preserving caller order."""
        unique_ids = list(dict.fromkeys(post_ids))
        if not unique_ids:
            return {}
        stmt = select(AuthorPost).where(
            AuthorPost.post_id.in_(unique_ids),
            AuthorPost.is_hidden.is_(False),
        )
        if excluded_user_ids:
            stmt = stmt.where(AuthorPost.author_id.not_in(list(excluded_user_ids)))
        by_id = {row.post_id: row for row in self._session.scalars(stmt)}
        return {pid: by_id[pid] for pid in unique_ids if pid in by_id}

    def list_by_author(
        self,
        author_id: int,
        page: PageRequest,
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> AuthorPostPage:
        """Keyset-paginated visible posts for `author_id`."""
        if author_id in excluded_user_ids:
            return AuthorPostPage(post_ids=[], end_cursor=None, has_next_page=False)
        stmt = (
            select(AuthorPost.post_id, AuthorPost.created_at)
            .where(
                AuthorPost.author_id == author_id,
                AuthorPost.is_hidden.is_(False),
            )
            .order_by(AuthorPost.created_at.desc(), AuthorPost.post_id.desc())
            .limit(page.first + 1)
        )
        if page.after is not None:
            payload = CursorCodec.decode(page.after)
            stmt = stmt.where(
                (AuthorPost.created_at < payload.created_at)
                | (
                    (AuthorPost.created_at == payload.created_at)
                    & (AuthorPost.post_id < payload.id)
                )
            )
        rows = list(self._session.execute(stmt).all())
        has_next = len(rows) > page.first
        page_rows = rows[: page.first]
        end_cursor = (
            CursorCodec.encode(page_rows[-1][1], page_rows[-1][0])
            if page_rows and has_next
            else None
        )
        return AuthorPostPage(
            post_ids=[int(pid) for pid, _ in page_rows],
            end_cursor=end_cursor,
            has_next_page=has_next,
        )

    def count_visible_by_author(self, author_id: int) -> int:
        """Count visible posts authored by `author_id`."""
        total = self._session.scalar(
            select(func.count())
            .select_from(AuthorPost)
            .where(AuthorPost.author_id == author_id, AuthorPost.is_hidden.is_(False))
        )
        return int(total or 0)
