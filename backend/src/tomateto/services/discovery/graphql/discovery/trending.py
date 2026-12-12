"""GraphQL projection of published trending dishes."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import strawberry
from strawberry.types import Info

from tomateto.contract.discovery_common import Cursor, Dish, PageInfo, PageInput
from tomateto.presentation.graphql.context import RequestContext
from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.business.discovery.trending_service import TrendingService


@strawberry.type
class TrendingEdge:
    cursor: Cursor
    node: Dish


@strawberry.type
class TrendingConnection:
    state: str
    edges: list[TrendingEdge]
    page_info: PageInfo


@dataclass(frozen=True)
class TrendingDependencies:
    service: TrendingService
    excluded_user_ids: frozenset[int]


TrendingFactory = Callable[[RequestContext], TrendingDependencies]


@strawberry.type
class TrendingQuery:
    @strawberry.field
    def trending(
        self, info: Info[RequestContext, None], page: PageInput | None = None
    ) -> TrendingConnection:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            factory = cast(TrendingFactory, request.app.state.trending_service_factory)
            dependencies = factory(info.context)
            selected = PageRequest.from_input(
                page.first if page else None,
                str(page.after) if page and page.after is not None else None,
            )
            principal = info.context.principal
            result = dependencies.service.get_trending(
                selected,
                principal.user_id if principal else None,
                excluded_user_ids=dependencies.excluded_user_ids,
            )
            return TrendingConnection(
                state=result.state,
                edges=[
                    TrendingEdge(
                        cursor=Cursor(edge.cursor),
                        node=Dish(id=strawberry.ID(str(edge.node.dish_id)), name=edge.node.name),
                    )
                    for edge in result.page.edges
                ],
                page_info=PageInfo(
                    end_cursor=Cursor(result.page.next_cursor) if result.page.next_cursor else None,
                    has_next_page=result.page.has_next,
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None
