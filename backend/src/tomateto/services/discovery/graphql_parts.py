"""Discovery entry points for the Sprint A core schema."""

from tomateto.services.discovery.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.services.discovery.graphql.discovery.search import SearchQuery
from tomateto.services.discovery.graphql.discovery.trending import TrendingQuery

QUERY_PARTS = (SearchQuery, TrendingQuery, AssistantQuery)
MUTATION_PARTS = (AssistantMutation,)
