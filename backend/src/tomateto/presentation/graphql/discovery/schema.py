"""Compatibility entry point: discovery operations now live in the root schema.

Old tests import `schema` / `ThreadedSchema` from here; both resolve to the
single root schema so no second GraphQL type set is built.
"""

from tomateto.presentation.graphql.schema import RootSchema, schema

ThreadedSchema = RootSchema

__all__ = ["ThreadedSchema", "schema"]
