"""Social post gateway backed by `contracts.py` Protocols and `author_posts` read model."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.social.contracts import (
    PostCard,
    PostCardsLookup,
    PostVisibility,
    UserProfileLookup,
    VisiblePost,
)
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository


@dataclass(frozen=True, slots=True)
class AuthorPage:
    """Một trang id bài của tác giả, kèm con trỏ đục `(created_at, id)`."""

    post_ids: list[int]
    end_cursor: str | None
    has_next_page: bool


class SocialPostRepository:
    """Social-owned gateway implementing `PostVisibility` and `PostCardsLookup`."""

    def __init__(
        self,
        session: Session,
        *,
        post_visibility: PostVisibility | None = None,
        post_cards: PostCardsLookup | None = None,
        profiles: UserProfileLookup | None = None,
    ) -> None:
        self._session = session
        self._author_posts = AuthorPostRepository(session)
        self._post_visibility = post_visibility
        self._post_cards = post_cards
        self._profiles = profiles

    def find_visible(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None:
        """Check post visibility via injected `PostVisibility` or Social's `author_posts`."""
        if self._post_visibility is not None:
            return self._post_visibility.find_visible(
                post_id, viewer_id, excluded_user_ids=excluded_user_ids
            )
        row = self._author_posts.find_visible(post_id, excluded_user_ids=excluded_user_ids)
        if row is None:
            return None
        return VisiblePost(post_id=row.post_id, author_id=row.author_id)

    def find_viewable(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None:
        """Alias for `find_visible` preserving the historical method name."""
        return self.find_visible(post_id, viewer_id, excluded_user_ids=excluded_user_ids)

    def read_cards(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostCard]:
        """Batch-load post cards via `PostCardsLookup` or `author_posts` read model."""
        if not post_ids:
            return {}
        if self._post_cards is not None:
            cards = self._post_cards.read_cards(
                post_ids, viewer_id, excluded_user_ids=excluded_user_ids
            )
            excluded = set(excluded_user_ids)
            return {
                pid: cards[pid]
                for pid in dict.fromkeys(post_ids)
                if pid in cards and cards[pid].author_id not in excluded
            }

        rows = self._author_posts.read_visible(post_ids, excluded_user_ids=excluded_user_ids)
        if not rows:
            return {}
        profiles_by_id = (
            self._profiles.get_profiles(list({row.author_id for row in rows.values()}))
            if self._profiles is not None
            else {}
        )
        cards_out: dict[int, PostCard] = {}
        for pid, row in rows.items():
            profile = profiles_by_id.get(row.author_id)
            author_name: str | None = None
            if profile is not None and profile.is_active:
                if viewer_id == row.author_id or "displayName" in profile.public_profile_fields:
                    author_name = profile.display_name
            cards_out[pid] = PostCard(
                post_id=row.post_id,
                author_id=row.author_id,
                author_display_name=author_name,
                caption=row.caption,
                first_image_url=row.first_image_url,
                created_at=row.created_at,
            )
        return cards_out

    def read(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostCard]:
        """Batch-load viewable post cards preserving input order."""
        return self.read_cards(post_ids, viewer_id, excluded_user_ids=excluded_user_ids)

    def list_by_author(
        self,
        author_id: int,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> AuthorPage:
        """Trang bài của `author_id` từ read model `author_posts`."""
        _ = viewer_id
        page_result = self._author_posts.list_by_author(
            author_id, page, excluded_user_ids=excluded_user_ids
        )
        return AuthorPage(
            post_ids=page_result.post_ids,
            end_cursor=page_result.end_cursor,
            has_next_page=page_result.has_next_page,
        )

    def count_visible_by_author(self, author_id: int) -> int:
        """Số bài đang hiển thị của tác giả (đọc từ `author_posts`)."""
        return self._author_posts.count_visible_by_author(author_id)
