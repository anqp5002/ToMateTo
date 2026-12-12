"""The standalone search subgraph returns an entity key for Content-owned posts."""

from typing import Protocol, cast

import strawberry
from sqlalchemy.orm import Session
from strawberry.federation.schema_directives import Key
from strawberry.types import Info

from tomateto.contract.discovery_common import Cursor, Dish, PageInfo, PageInput
from tomateto.contract.search import Restaurant, SearchType
from tomateto.presentation.graphql.context import RequestContext
from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.business.discovery.search_service import DiscoverySearchService
from tomateto.services.discovery.dataaccess.discovery.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.graphql.discovery.search import _kind


@strawberry.federation.type(name="Post", keys=[Key(fields="id", resolvable=False)])
class PostReference:
    id: strawberry.ID


@strawberry.federation.type(name="PublicUser", keys=[Key(fields="id", resolvable=False)])
class PublicUserReference:
    id: strawberry.ID


@strawberry.type(name="SearchResult")
class FederatedSearchResult:
    type: SearchType
    dish: Dish | None = None
    restaurant: Restaurant | None = None
    post: PostReference | None = None


@strawberry.type(name="SearchEdge")
class FederatedSearchEdge:
    cursor: Cursor
    node: FederatedSearchResult


@strawberry.type(name="SearchConnection")
class FederatedSearchConnection:
    edges: list[FederatedSearchEdge]
    page_info: PageInfo


class SearchScope(Protocol):
    session: Session

    def visible_ids(self, context: RequestContext) -> frozenset[int]: ...


@strawberry.type
class FederatedSearchQuery:
    @strawberry.field
    def search(
        self,
        info: Info[RequestContext, None],
        query: str,
        type: SearchType | None = None,
        page: PageInput | None = None,
    ) -> FederatedSearchConnection:
        try:
            context = info.context
            scope = cast(SearchScope, context.scope)
            selected = PageRequest.from_input(
                page.first if page else None,
                str(page.after) if page and page.after is not None else None,
            )
            service = DiscoverySearchService(
                SearchRepository(scope.session, use_post_projection=True)
            )
            result = service.search(
                query,
                selected,
                context.principal.user_id if context.principal else None,
                excluded_user_ids=scope.visible_ids(context),
                type_filter=_kind(type),
            )
            restaurant_ids = [hit.item_id for hit in result.items if hit.kind == "RESTAURANT"]
            restaurants = SearchDetailsRepository(scope.session).list_restaurants(restaurant_ids)
            edges = []
            for edge in result.edges:
                hit = edge.node
                item_id = strawberry.ID(str(hit.item_id))
                if hit.kind == "DISH":
                    node = FederatedSearchResult(
                        type=SearchType.DISH, dish=Dish(id=item_id, name=hit.title)
                    )
                elif hit.kind == "POST":
                    node = FederatedSearchResult(
                        type=SearchType.POST, post=PostReference(id=item_id)
                    )
                else:
                    row = restaurants.get(hit.item_id)
                    if row is None:
                        continue
                    node = FederatedSearchResult(
                        type=SearchType.RESTAURANT,
                        restaurant=Restaurant(
                            id=item_id,
                            name=row.name,
                            address=row.address,
                            latitude=row.latitude,
                            longitude=row.longitude,
                        ),
                    )
                edges.append(FederatedSearchEdge(cursor=Cursor(edge.cursor), node=node))
            return FederatedSearchConnection(
                edges=edges,
                page_info=PageInfo(
                    end_cursor=Cursor(result.next_cursor) if result.next_cursor else None,
                    has_next_page=result.has_next,
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None
