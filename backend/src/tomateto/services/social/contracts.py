"""Cross-service integration contracts (Protocols and DTOs) for the Social service.

Composition root (`bootstrap/adapters/`) wires concrete implementations of these
Protocols in-process during Sprint A without cross-service imports inside `services.social`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class VisiblePost:
    """Minimal post visibility metadata required by Social write operations."""

    post_id: int
    author_id: int


@dataclass(frozen=True, slots=True)
class UserProfile:
    """Public/visible user profile snapshot provided by Identity."""

    id: int
    username: str | None
    display_name: str
    bio: str | None
    avatar_url: str | None
    public_profile_fields: tuple[str, ...]
    is_active: bool = True


@dataclass(frozen=True, slots=True)
class PostCard:
    """Batch post card fields provided by Content (or Social's `author_posts` read model)."""

    post_id: int
    author_id: int
    author_display_name: str | None
    caption: str | None
    first_image_url: str | None
    created_at: datetime


class PostVisibility(Protocol):
    """Check whether a post is viewable by `viewer_id` (not hidden and author not excluded)."""

    def find_visible(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None: ...


class UserProfileLookup(Protocol):
    """Batch lookup of user profiles from Identity."""

    def get_profiles(self, user_ids: Sequence[int]) -> dict[int, UserProfile]: ...


class PostCardsLookup(Protocol):
    """Batch lookup of viewable post cards for `PostSummaryBuilder`."""

    def read_cards(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostCard]: ...
