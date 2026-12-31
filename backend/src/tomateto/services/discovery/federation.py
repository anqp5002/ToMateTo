"""Strawberry Federation subgraph schema for the discovery service."""

from __future__ import annotations

from typing import cast

import strawberry
from strawberry.tools import merge_types
from strawberry.types import Info

from tomateto.service_kit.common_types import Cursor, PageInfo, PageInput, Restaurant
from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.federation_sdl import subgraph_sdl
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.http_principal import SubgraphSchema
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.dataaccess.search_repository import SearchKind
from tomateto.services.discovery.presentation.discovery_common import Dish
from tomateto.services.discovery.presentation.graphql.assistant import (
    AssistantMutation,
    AssistantQuery,
)
from tomateto.services.discovery.presentation.graphql.federated_post import Post
from tomateto.services.discovery.presentation.graphql.nearby import NearbyQuery
from tomateto.services.discovery.presentation.graphql.random_dish import RandomDishQuery
from tomateto.services.discovery.presentation.graphql.search import SearchFactory
from tomateto.services.discovery.presentation.graphql.taste import TasteMutation, TasteQuery
from tomateto.services.discovery.presentation.graphql.trending import TrendingQuery
from tomateto.services.discovery.presentation.search_types import SearchType


@strawberry.type(name="SearchResult")
class FederatedSearchResult:
    """Federated search hit referencing Post by key."""

    type: SearchType
    dish: Dish | None = None
    restaurant: Restaurant | None = None
    post: Post | None = None


@strawberry.type(name="SearchEdge")
class FederatedSearchEdge:
    """Cursor edge for a federated search hit."""

    cursor: Cursor
    node: FederatedSearchResult


@strawberry.type(name="SearchConnection")
class FederatedSearchConnection:
    """Relay-style connection for federated search hits."""

    edges: list[FederatedSearchEdge]
    page_info: PageInfo


def _kind(value: SearchType | None) -> SearchKind | None:
    if value is SearchType.DISH:
        return "DISH"
    if value is SearchType.RESTAURANT:
        return "RESTAURANT"
    if value is SearchType.POST:
        return "POST"
    return None


@strawberry.type
class SearchFederationQuery:
    """Federated search query resolving post references via Post keys."""

    @strawberry.field
    def search(
        self,
        info: Info[RequestContext, None],
        query: str,
        type: SearchType | None = None,
        page: PageInput | None = None,
    ) -> FederatedSearchConnection:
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
            edges: list[FederatedSearchEdge] = []
            for edge in result.page.edges:
                hit = edge.node
                if hit.kind == "DISH":
                    node = FederatedSearchResult(
                        type=SearchType.DISH,
                        dish=Dish(id=strawberry.ID(str(hit.item_id)), name=hit.title),
                    )
                elif hit.kind == "RESTAURANT":
                    row = result.restaurants[hit.item_id]
                    node = FederatedSearchResult(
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
                    post_card = result.posts[hit.item_id]
                    node = FederatedSearchResult(
                        type=SearchType.POST,
                        post=Post(id=post_card.id),
                    )
                edges.append(FederatedSearchEdge(cursor=Cursor(edge.cursor), node=node))
            return FederatedSearchConnection(
                edges=edges,
                page_info=PageInfo(
                    end_cursor=Cursor(result.page.next_cursor) if result.page.next_cursor else None,
                    has_next_page=result.page.has_next,
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None


DiscoveryFederationQuery = merge_types(
    "Query",
    (
        SearchFederationQuery,
        TrendingQuery,
        AssistantQuery,
        NearbyQuery,
        RandomDishQuery,
        TasteQuery,
    ),
)
DiscoveryFederationMutation = merge_types("Mutation", (AssistantMutation, TasteMutation))

schema = SubgraphSchema(
    query=DiscoveryFederationQuery,
    mutation=DiscoveryFederationMutation,
    types=[Post],
    enable_federation_2=True,
)


def export_sdl() -> str:
    """Return the Strawberry Federation SDL for the discovery subgraph."""
    return subgraph_sdl(schema)


__all__ = [
    "DiscoveryFederationMutation",
    "DiscoveryFederationQuery",
    "FederatedSearchConnection",
    "FederatedSearchEdge",
    "FederatedSearchResult",
    "Post",
    "SearchFederationQuery",
    "export_sdl",
    "schema",
]
