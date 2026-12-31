"""Shared non-resolvable federated Post key reference for Discovery subgraph types."""

from __future__ import annotations

import strawberry
from strawberry.federation.schema_directives import Key


@strawberry.federation.type(keys=[Key(fields="id", resolvable=False)])
class Post:
    """Non-resolvable federated Post key reference resolved by content and social."""

    id: strawberry.ID


__all__ = ["Post"]
