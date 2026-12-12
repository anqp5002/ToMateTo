"""Cross-service lookup Protocols and DTOs owned by the Content service."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True, slots=True)
class AuthorSummary:
    """Public author fields already filtered by `public_profile_fields` allowlist."""

    user_id: int
    display_name: str | None
    avatar_url: str | None


@dataclass(frozen=True, slots=True)
class ViewerPostState:
    """Viewer-scoped social engagement metrics for a single post."""

    post_id: int
    like_count: int
    is_liked: bool | None
    is_saved: bool | None


@dataclass(frozen=True, slots=True)
class TrendingItem:
    """A single scored post returned by Discovery's trending feed."""

    post_id: int
    score: Decimal


@dataclass(frozen=True, slots=True)
class TrendingPage:
    """Paged trending post IDs/scores pinned to a `run_id`."""

    run_id: int | None
    items: list[TrendingItem]
    has_next_page: bool


class AuthorLookup(Protocol):
    """Batch lookup for post authors (no N+1)."""

    def batch_get(
        self, author_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, AuthorSummary]: ...


class ViewerStateLookup(Protocol):
    """Batch lookup for like counts and viewer-specific like/save state (no N+1)."""

    def batch_get(
        self, post_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, ViewerPostState]: ...


class BlockLookup(Protocol):
    """Two-way block lookup returning excluded user IDs for a viewer."""

    def for_viewer(self, viewer_id: int) -> frozenset[int]: ...


class TrendingLookup(Protocol):
    """Trending post IDs/scores lookup backed by Discovery (timeout <= 300 ms)."""

    def fetch_posts(
        self,
        *,
        run_id: int | None,
        after_score: Decimal | None,
        after_post_id: int | None,
        first: int,
        excluded_user_ids: Collection[int] = (),
    ) -> TrendingPage: ...


__all__ = [
    "AuthorLookup",
    "AuthorSummary",
    "BlockLookup",
    "TrendingItem",
    "TrendingLookup",
    "TrendingPage",
    "ViewerPostState",
    "ViewerStateLookup",
]
