"""Adapter ghép Discovery ↔ Post/Content: dựng `Post` card cho kết quả tìm kiếm.

`business/discovery/search_view.py` chỉ biết port `SearchPostCards`; lớp này cài
port bằng projection đọc sẵn có của Content (`PostProjection.read`) nên cả trang
chỉ tốn **một** truy vấn (không N+1). Projection đã lọc bài ẩn, chặn hai chiều
theo viewer và allowlist `public_profile_fields` cho `displayName`/`avatarUrl`
(O4), nên adapter không viết lại logic nghiệp vụ.

Lead gắn factory vào app: `state.search_post_cards_factory = build_search_post_cards`.
"""

from __future__ import annotations

from typing import cast

from sqlalchemy.orm import Session

from tomateto.dataaccess.content.post_projection import PostProjection
from tomateto.presentation.content_graphql import post_type
from tomateto.presentation.graphql.common_types import Post
from tomateto.presentation.graphql.context import RequestContext
from tomateto.services.discovery.business.discovery.search_view import SearchPostCards


class ProjectionSearchPostCards:
    """Cài `SearchPostCards` bằng `PostProjection`: một lô, một truy vấn."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def build_search_cards(
        self,
        post_ids: list[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, Post]:
        if not post_ids:
            return {}
        # `read` lọc is_hidden, chặn hai chiều theo viewer và allowlist công khai.
        views = PostProjection(self._session).read(post_ids, viewer_id)
        excluded = set(excluded_user_ids)
        return {
            post_id: post_type(view)
            for post_id, view in views.items()
            if view.user_id not in excluded
        }


def build_search_post_cards(context: RequestContext) -> SearchPostCards:
    """Factory cho `app.state.search_post_cards_factory` (session của request)."""
    session = cast(Session, context.scope.session)  # type: ignore[attr-defined]
    return ProjectionSearchPostCards(session)


__all__ = ["ProjectionSearchPostCards", "build_search_post_cards"]
