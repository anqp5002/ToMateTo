"""Tổng hợp bài theo lô cho Social (S9.1–S9.4).

Một trang chỉ một lần `PostProjection.read` (ảnh, đếm thích, đã thích/đã lưu và
`displayName`/`avatarUrl` theo allowlist `public_profile_fields` đều nằm trong
câu SQL đó), không N+1.

`comment_count` vẫn là 0: S9 chưa có bình luận (Giả thuyết, xem REPORT_H1).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from tomateto.dataaccess.content.post_projection import PostView


@dataclass(frozen=True, slots=True)
class PostSummary:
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
    """Dựng `PostSummary` từ `PostView` của `PostProjection.read` (một lô)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def build(self, viewer_id: int | None, posts: Sequence[PostView]) -> list[PostSummary]:
        _ = viewer_id, self._session  # dữ liệu đã theo viewer trong projection
        return [summary(post) for post in posts]


def summary(post: PostView) -> PostSummary:
    """Ảnh đầu tiên theo `position` nhỏ nhất; tác giả giữ nguyên giá trị allowlist."""
    first_image = min(post.images, key=lambda image: (image.position, image.id), default=None)
    return PostSummary(
        post_id=post.id,
        author_id=post.user_id,
        author_display_name=post.author_name,
        caption_excerpt=post.caption[:140] if post.caption is not None else None,
        first_image_url=first_image.url if first_image is not None else None,
        like_count=post.like_count,
        comment_count=0,
        liked_by_me=bool(post.is_liked),
        saved_by_me=bool(post.is_saved),
        created_at=post.created_at,
    )
