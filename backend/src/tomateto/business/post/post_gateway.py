"""Adapter Social → bản thật của Content (thay bản giả điểm nối 7).

Mọi điểm đọc bài của Social đi qua đây để dùng đúng `PostRepository.find_viewable`
và `PostProjection` của Content, thay vì giữ bản giả. Hai bất biến của S9.4:
`excluded_user_ids` **bắt buộc** (không mặc định) và bài ẩn/bị chặn trả `None`
để tầng service ném `NOT_FOUND`. Cursor vẫn là `CursorCodec` đục trên khoá
`(created_at, id)`; thứ tự `created_at DESC, id DESC` do `PostProjection` giữ.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from tomateto.dataaccess.content.post_projection import PostProjection, PostView
from tomateto.dataaccess.content.post_repo import PostRepository
from tomateto.service_kit.legacy_pagination import CursorCodec, PageRequest


@dataclass(frozen=True, slots=True)
class AuthorPage:
    """Một trang id bài của tác giả, kèm con trỏ đục `(created_at, id)`."""

    post_ids: list[int]
    end_cursor: str | None
    has_next_page: bool


class SocialPostRepository:
    """Bọc bản thật của Content cho ba service Social và `PostSummaryBuilder`."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._posts = PostRepository(session)
        self._projection = PostProjection(session)

    def find_viewable(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> PostView | None:
        """Bài đang hiển thị và tác giả không bị loại; ẩn/chặn → `None` (S9.4)."""
        record = self._posts.find_viewable(post_id, viewer_id, excluded_user_ids=excluded_user_ids)
        if record is None:
            return None
        return self._projection.read([record.id], viewer_id, own_hidden=False).get(record.id)

    def read(
        self,
        post_ids: list[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostView]:
        """Đọc một lô theo thứ tự đầu vào; loại tác giả trong `excluded_user_ids`."""
        if not post_ids:
            return {}
        views = self._projection.read(post_ids, viewer_id)
        excluded = set(excluded_user_ids)
        return {
            post_id: views[post_id]
            for post_id in dict.fromkeys(post_ids)
            if post_id in views and views[post_id].user_id not in excluded
        }

    def list_by_author(
        self,
        author_id: int,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> AuthorPage:
        """Trang bài của `author_id`, keyset `(created_at, id)` như bản thật của Content."""
        after_time, after_id = None, None
        if page.after is not None:
            payload = CursorCodec.decode(page.after)
            after_time, after_id = payload.created_at, payload.id
        items, has_next_page = self._projection.list_latest_ids(
            page.first,
            viewer_id,
            author_id=author_id,
            after_time=after_time,
            after_id=after_id,
            excluded_user_ids=excluded_user_ids,
        )
        end_cursor = (
            CursorCodec.encode(items[-1][1], items[-1][0]) if items and has_next_page else None
        )
        return AuthorPage([post_id for post_id, _ in items], end_cursor, has_next_page)

    def count_visible_by_author(self, author_id: int) -> int:
        """Số bài đang hiển thị của tác giả (dùng cho `Profile.postCount`)."""
        return self._posts.count_visible_by_author(author_id)
