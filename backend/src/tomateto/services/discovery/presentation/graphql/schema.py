"""Standalone GraphQL subgraph schema for the Discovery service."""

from __future__ import annotations

import strawberry
from strawberry.tools import merge_types

from tomateto.services.discovery.graphql_parts import MUTATION, QUERY

DiscoveryQuery = merge_types("DiscoveryQuery", tuple(QUERY))
DiscoveryMutation = merge_types("DiscoveryMutation", tuple(MUTATION))
schema = strawberry.Schema(query=DiscoveryQuery, mutation=DiscoveryMutation)

__all__ = ["DiscoveryMutation", "DiscoveryQuery", "schema"]
