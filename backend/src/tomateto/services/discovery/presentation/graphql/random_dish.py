"""GraphQL query for an eligible random dish."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import strawberry
from strawberry.types import Info

from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.discovery.business.random_dish import RandomDishService
from tomateto.services.discovery.presentation.discovery_common import Dish


@strawberry.type
class DishSuggestion:
    dish: Dish | None
    reason: str | None
    state: str


@dataclass(frozen=True)
class RandomDishDependencies:
    service: RandomDishService
    excluded_user_ids: frozenset[int]


RandomDishFactory = Callable[[RequestContext], RandomDishDependencies]


@strawberry.type
class RandomDishQuery:
    @strawberry.field
    def random_dish(self, info: Info[RequestContext, None]) -> DishSuggestion | None:
        try:
            context = info.context
            if context.request is None:
                raise RuntimeError("Missing request context")
            factory = cast(RandomDishFactory, context.request.app.state.random_dish_service_factory)
            dependencies = factory(context)
            suggestion = dependencies.service.choose_random_dish(
                context.principal.user_id if context.principal else None,
                excluded_user_ids=dependencies.excluded_user_ids,
            )
            dish = suggestion.dish
            return DishSuggestion(
                dish=Dish(id=strawberry.ID(str(dish.dish_id)), name=dish.name) if dish else None,
                reason=suggestion.reason,
                state=suggestion.state,
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None
