"""STUB điểm nối 7: DB 4.2 thay (PostRepository.findById/listByAuthor trên nhánh
db-s9-content-core dùng find_by_id/list_by_author, khác chữ ký).

Truy vấn SQL thẳng bảng `posts` (T09) để phục vụ S9.1–S9.4 mà không phụ thuộc
model ORM của nhánh 4.2. Tham số `excluded_user_ids` bắt buộc, không mặc định
để mọi điểm đọc bài đều đi qua bộ lọc chặn (S9.4 bước 2).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, column, func, or_, select, table
from sqlalchemy.orm import Session

from tomateto._stubs.pagination import CursorCodec, PageRequest

_posts = table(
    "posts",
    column("id"),
    column("user_id"),
    column("caption"),
    column("is_hidden"),
    column("created_at"),
)


@dataclass(frozen=True, slots=True)
class PostRow:
    """Bản ghi bài viết tối thiểu cho luồng social (T09 `posts`)."""

    id: int
    author_id: int
    caption: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PostPage:
    """Một trang bài viết theo con trỏ `(created_at, id)`."""

    items: list[PostRow]
    end_cursor: str | None
    has_next_page: bool


class StubPostRepository:
    """Bản giả PostRepository đọc trực tiếp bảng `posts` trên PostgreSQL."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def find_viewable(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> PostRow | None:
        """Tìm bài đang hiển thị (`is_hidden = false`) và tác giả không bị loại."""
        _ = viewer_id
        stmt = select(
            _posts.c.id,
            _posts.c.user_id,
            _posts.c.caption,
            _posts.c.created_at,
        ).where(_posts.c.id == post_id, _posts.c.is_hidden.is_(False))
        if excluded_user_ids:
            stmt = stmt.where(_posts.c.user_id.not_in(excluded_user_ids))
        row = self._session.execute(stmt).first()
        if row is None:
            return None
        return PostRow(
            id=int(row[0]),
            author_id=int(row[1]),
            caption=row[2],
            created_at=row[3],
        )

    def find_viewable_by_ids(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostRow]:
        """Lấy hàng loạt bài hiển thị theo danh sách `post_ids` trong một truy vấn."""
        _ = viewer_id
        unique_ids = list(dict.fromkeys(post_ids))
        if not unique_ids:
            return {}
        stmt = select(
            _posts.c.id,
            _posts.c.user_id,
            _posts.c.caption,
            _posts.c.created_at,
        ).where(_posts.c.id.in_(unique_ids), _posts.c.is_hidden.is_(False))
        if excluded_user_ids:
            stmt = stmt.where(_posts.c.user_id.not_in(excluded_user_ids))
        rows = self._session.execute(stmt).all()
        return {
            int(row[0]): PostRow(
                id=int(row[0]),
                author_id=int(row[1]),
                caption=row[2],
                created_at=row[3],
            )
            for row in rows
        }

    def list_by_author(
        self,
        author_id: int,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> PostPage:
        """Danh sách bài hiển thị của `author_id`, mới nhất trước, cursor `(created_at, id)`."""
        _ = viewer_id
        stmt = select(
            _posts.c.id,
            _posts.c.user_id,
            _posts.c.caption,
            _posts.c.created_at,
        ).where(_posts.c.user_id == author_id, _posts.c.is_hidden.is_(False))

        if page.after is not None:
            payload = CursorCodec.decode(page.after)
            stmt = stmt.where(
                or_(
                    _posts.c.created_at < payload.created_at,
                    and_(
                        _posts.c.created_at == payload.created_at,
                        _posts.c.id < payload.id,
                    ),
                )
            )

        if excluded_user_ids:
            stmt = stmt.where(_posts.c.user_id.not_in(excluded_user_ids))

        stmt = stmt.order_by(_posts.c.created_at.desc(), _posts.c.id.desc()).limit(page.first + 1)
        rows = self._session.execute(stmt).all()
        has_next = len(rows) > page.first
        page_rows = rows[: page.first]
        items = [
            PostRow(
                id=int(row[0]),
                author_id=int(row[1]),
                caption=row[2],
                created_at=row[3],
            )
            for row in page_rows
        ]
        end_cursor = (
            CursorCodec.encode(items[-1].created_at, items[-1].id) if items and has_next else None
        )
        return PostPage(items=items, end_cursor=end_cursor, has_next_page=has_next)

    def count_visible_by_author(self, author_id: int) -> int:
        """Đếm số bài đang hiển thị (`is_hidden = false`) của một tác giả."""
        total = self._session.scalar(
            select(func.count())
            .select_from(_posts)
            .where(_posts.c.user_id == author_id, _posts.c.is_hidden.is_(False))
        )
        return int(total or 0)
