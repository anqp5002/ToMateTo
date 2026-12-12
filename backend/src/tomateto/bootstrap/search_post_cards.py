"""Adapter ghép Discovery ↔ Post/Content: dựng `Post` card cho kết quả tìm kiếm.

`services/discovery/business/search_view.py` chỉ biết port `SearchPostCards`; lớp này cài
port bằng projection đọc sẵn có của Content (`PostProjection.read`) nên cả trang
chỉ tốn **một** truy vấn (không N+1).
"""

from __future__ import annotations

from typing import cast

from sqlalchemy.orm import Session

from tomateto.bootstrap.adapters.content_adapters import SqlAuthorLookup, SqlViewerStateLookup
from tomateto.service_kit.common_types import Post
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.content.contracts import (
    AuthorLookup,
    BlockLookup,
    ViewerStateLookup,
)
from tomateto.services.content.dataaccess.post_projection import PostProjection
from tomateto.services.content.presentation.content_graphql import post_type
from tomateto.services.discovery.contracts import SearchPostCards
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for


class ProjectionSearchPostCards:
    """Cài `SearchPostCards` bằng `PostProjection`: một lô, một truy vấn."""

    def __init__(
        self,
        session: Session,
        *,
        author_lookup: AuthorLookup | None = None,
        viewer_state_lookup: ViewerStateLookup | None = None,
        block_lookup: BlockLookup | None = None,
    ) -> None:
        self._session = session
        self._author_lookup = author_lookup
        self._viewer_state_lookup = viewer_state_lookup
        self._block_lookup = block_lookup

    def build_search_cards(
        self,
        post_ids: list[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, Post]:
        if not post_ids:
            return {}
        projection = PostProjection(
            self._session,
            author_lookup=self._author_lookup,
            viewer_state_lookup=self._viewer_state_lookup,
            block_lookup=self._block_lookup,
        )
        views = projection.read(post_ids, viewer_id)
        excluded = set(excluded_user_ids)
        return {
            post_id: post_type(view)
            for post_id, view in views.items()
            if view.user_id not in excluded
        }


def build_search_post_cards(context: RequestContext) -> SearchPostCards:
    """Factory cho `app.state.search_post_cards_factory` (session của request)."""
    session = cast(Session, context.scope.session)  # type: ignore[attr-defined]
    return ProjectionSearchPostCards(
        session,
        author_lookup=SqlAuthorLookup(session),
        viewer_state_lookup=SqlViewerStateLookup(session),
        block_lookup=block_filter_for(context),
    )


__all__ = ["ProjectionSearchPostCards", "build_search_post_cards"]
