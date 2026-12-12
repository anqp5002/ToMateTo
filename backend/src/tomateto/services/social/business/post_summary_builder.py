"""Batch post summary builder owned by Social (`likes` and `collections`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from tomateto.services.social.contracts import PostCard, PostCardsLookup, UserProfileLookup
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository


@dataclass(frozen=True, slots=True)
class PostSummary:
    """Compact summary DTO for `profilePosts` and `collectionItems`."""

    post_id: int
    author_id: int
    author_display_name: str | None
    caption_excerpt: str | None
    first_image_url: str | None
    like_count: int
    comment_count: int
    liked_by_me: bool
    saved_by_me: bool
    created_at: datetime


class PostSummaryBuilder:
    """Build `PostSummary` lists in bounded batch queries (no N+1)."""

    def __init__(
        self,
        session: Session,
        *,
        likes: LikeRepository | None = None,
        collections: CollectionRepository | None = None,
        profiles: UserProfileLookup | None = None,
        post_cards: PostCardsLookup | None = None,
    ) -> None:
        self._session = session
        self._likes = likes or LikeRepository(session)
        self._collections = collections or CollectionRepository(session)
        self._profiles = profiles
        self._post_cards = post_cards

    def build(self, viewer_id: int | None, posts: Sequence[PostCard]) -> list[PostSummary]:
        """Hydrate `like_count`, `liked_by_me`, `saved_by_me` and author names in batch."""
        if not posts:
            return []
        post_ids = [post.post_id for post in posts]
        like_counts = self._likes.counts_by_post(post_ids)
        liked_ids = self._likes.liked_by_user(viewer_id, post_ids)
        saved_ids = self._collections.saved_by_user(viewer_id, post_ids)

        profiles_by_id = {}
        if self._profiles is not None and any(post.author_display_name is None for post in posts):
            author_ids = list(
                {post.author_id for post in posts if post.author_display_name is None}
            )
            profiles_by_id = self._profiles.get_profiles(author_ids)

        results: list[PostSummary] = []
        for post in posts:
            author_name = post.author_display_name
            if author_name is None and post.author_id in profiles_by_id:
                profile = profiles_by_id[post.author_id]
                if profile.is_active and (
                    viewer_id == post.author_id or "displayName" in profile.public_profile_fields
                ):
                    author_name = profile.display_name
            results.append(
                PostSummary(
                    post_id=post.post_id,
                    author_id=post.author_id,
                    author_display_name=author_name,
                    caption_excerpt=post.caption[:140] if post.caption is not None else None,
                    first_image_url=post.first_image_url,
                    like_count=like_counts.get(post.post_id, 0),
                    comment_count=0,
                    liked_by_me=post.post_id in liked_ids,
                    saved_by_me=post.post_id in saved_ids,
                    created_at=post.created_at,
                )
            )
        return results

    def build_for_ids(
        self,
        viewer_id: int | None,
        post_ids: Sequence[int],
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> list[PostSummary]:
        """Resolve post cards by ID via `PostCardsLookup` (or `author_posts`) then build."""
        if not post_ids:
            return []
        if self._post_cards is not None:
            cards = self._post_cards.read_cards(
                post_ids, viewer_id, excluded_user_ids=excluded_user_ids
            )
        else:
            rows = AuthorPostRepository(self._session).read_visible(
                post_ids, excluded_user_ids=excluded_user_ids
            )
            cards = {
                pid: PostCard(
                    post_id=row.post_id,
                    author_id=row.author_id,
                    author_display_name=None,
                    caption=row.caption,
                    first_image_url=row.first_image_url,
                    created_at=row.created_at,
                )
                for pid, row in rows.items()
            }
        ordered = [cards[pid] for pid in post_ids if pid in cards]
        return self.build(viewer_id, ordered)
