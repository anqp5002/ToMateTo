"""Fixed service registry for assembling the root GraphQL schema.

Kept separate from ``tomateto.main`` to avoid circular imports between
``main`` and ``presentation.graphql.schema``.
"""

from typing import Protocol

from tomateto.services.content import graphql_parts as content
from tomateto.services.discovery import graphql_parts as discovery
from tomateto.services.identity import graphql_parts as identity
from tomateto.services.notification import graphql_parts as notification
from tomateto.services.social import graphql_parts as social


class GraphQLPartsModule(Protocol):
    """Contract for a service's ``graphql_parts`` module."""

    QUERY: list[type]
    MUTATION: list[type]


PARTS: tuple[GraphQLPartsModule, ...] = (
    identity,
    content,
    social,
    notification,
    discovery,
)
