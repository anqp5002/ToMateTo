"""Standalone GraphQL subgraph schema for the Discovery service."""

from __future__ import annotations

import strawberry
from strawberry.tools import merge_types

from tomateto.services.discovery.presentation.graphql.assistant import (
    AssistantMutation,
    AssistantQuery,
)
from tomateto.services.discovery.presentation.graphql.search import SearchQuery
from tomateto.services.discovery.presentation.graphql.trending import TrendingQuery

DiscoveryQuery = merge_types("DiscoveryQuery", (SearchQuery, TrendingQuery, AssistantQuery))
DiscoveryMutation = merge_types("DiscoveryMutation", (AssistantMutation,))
schema = strawberry.Schema(query=DiscoveryQuery, mutation=DiscoveryMutation)

__all__ = ["DiscoveryMutation", "DiscoveryQuery", "schema"]
