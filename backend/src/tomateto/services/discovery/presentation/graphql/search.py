"""GraphQL search; post cards must come from the Lead's integration adapter."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import strawberry
from strawberry.types import Info

from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.business.search_view import SearchViewService
from tomateto.services.discovery.dataaccess.search_repository import SearchKind
from tomateto.services.discovery.presentation.discovery_common import (
    Cursor,
    Dish,
    PageInfo,
    PageInput,
)
from tomateto.services.discovery.presentation.search_types import (
    Restaurant,
    SearchConnection,
    SearchEdge,
    SearchResult,
    SearchType,
)


@dataclass(frozen=True)
class SearchDependencies:
    service: SearchViewService
    excluded_user_ids: frozenset[int]


SearchFactory = Callable[[RequestContext], SearchDependencies]


def _kind(value: SearchType | None) -> SearchKind | None:
    if value is SearchType.DISH:
        return "DISH"
    if value is SearchType.RESTAURANT:
        return "RESTAURANT"
    if value is SearchType.POST:
        return "POST"
    return None


@strawberry.type
class SearchQuery:
    @strawberry.field
    def search(
        self,
        info: Info[RequestContext, None],
        query: str,
        type: SearchType | None = None,
        page: PageInput | None = None,
    ) -> SearchConnection:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            dependencies = cast(SearchFactory, request.app.state.search_service_factory)(
                info.context
            )
            selected = PageRequest.from_input(
                page.first if page else None,
                str(page.after) if page and page.after is not None else None,
            )
            principal = info.context.principal
            result = dependencies.service.search(
                query,
                selected,
                principal.user_id if principal else None,
                excluded_user_ids=dependencies.excluded_user_ids,
                type_filter=_kind(type),
            )
            edges: list[SearchEdge] = []
            for edge in result.page.edges:
                hit = edge.node
                if hit.kind == "DISH":
                    node = SearchResult(
                        type=SearchType.DISH,
                        dish=Dish(id=strawberry.ID(str(hit.item_id)), name=hit.title),
                    )
                elif hit.kind == "RESTAURANT":
                    row = result.restaurants[hit.item_id]
                    node = SearchResult(
                        type=SearchType.RESTAURANT,
                        restaurant=Restaurant(
                            id=strawberry.ID(str(row.id)),
                            name=row.name,
                            address=row.address,
                            latitude=row.latitude,
                            longitude=row.longitude,
                        ),
                    )
                else:
                    node = SearchResult(type=SearchType.POST, post=result.posts[hit.item_id])
                edges.append(SearchEdge(cursor=Cursor(edge.cursor), node=node))
            return SearchConnection(
                edges=edges,
                page_info=PageInfo(
                    end_cursor=Cursor(result.page.next_cursor) if result.page.next_cursor else None,
                    has_next_page=result.page.has_next,
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None
