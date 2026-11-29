"""Điểm nối 9: tổng hợp bài theo lô; chờ 4.1/4.2 thay ảnh và số bình luận."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

from tomateto._stubs.post_repository import PostRow
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository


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
    def __init__(self, session: Session) -> None:
        self._session = session
        self._likes = LikeRepository(session)
        self._collections = CollectionRepository(session)

    def build(self, viewer_id: int | None, posts: Sequence[PostRow]) -> list[PostSummary]:
        if not posts:
            return []
        ids = [post.id for post in posts]
        counts = self._likes.counts_by_post(ids)
        liked = self._likes.liked_by_user(viewer_id, ids)
        saved = self._collections.saved_by_user(viewer_id, ids)
        users = table("users", column("id"), column("display_name"))
        names: dict[int, str | None] = {
            int(row[0]): row[1]
            for row in self._session.execute(
                select(users.c.id, users.c.display_name).where(
                    users.c.id.in_({post.author_id for post in posts})
                )
            ).all()
        }
        return [
            PostSummary(
                post.id,
                post.author_id,
                names.get(post.author_id),
                post.caption[:140] if post.caption is not None else None,
                None,
                counts.get(post.id, 0),
                0,
                post.id in liked,
                post.id in saved,
                post.created_at,
            )
            for post in posts
        ]
