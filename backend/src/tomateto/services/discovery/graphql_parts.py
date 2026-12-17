"""GraphQL schema parts exposed by the discovery service."""

from tomateto.services.discovery.presentation.graphql.assistant import (
    AssistantMutation,
    AssistantQuery,
)
from tomateto.services.discovery.presentation.graphql.nearby import NearbyQuery
from tomateto.services.discovery.presentation.graphql.random_dish import RandomDishQuery
from tomateto.services.discovery.presentation.graphql.search import SearchQuery
from tomateto.services.discovery.presentation.graphql.trending import TrendingQuery

QUERY: list[type] = [SearchQuery, TrendingQuery, AssistantQuery, NearbyQuery, RandomDishQuery]
MUTATION: list[type] = [AssistantMutation]

__all__ = ["MUTATION", "QUERY"]
