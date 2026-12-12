"""GraphQL schema parts exposed by the discovery service."""

from tomateto.services.discovery.presentation.graphql.assistant import (
    AssistantMutation,
    AssistantQuery,
)
from tomateto.services.discovery.presentation.graphql.search import SearchQuery
from tomateto.services.discovery.presentation.graphql.trending import TrendingQuery

QUERY: list[type] = [SearchQuery, TrendingQuery, AssistantQuery]
MUTATION: list[type] = [AssistantMutation]

__all__ = ["MUTATION", "QUERY"]
