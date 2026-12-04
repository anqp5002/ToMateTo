"""Schema GraphQL tổng hợp cho nhóm 4.3 Social (STUB điểm nối 4: BE 4.4 thay).

Gộp Query và Mutation của cả hai pane (`coder-main` + `coder2`) bằng
`strawberry.tools.merge_types`, kèm ánh xạ `DomainError` sang `extensions.code`
và `extensions.fieldErrors` theo DOC 5.2-A §6.
"""

from __future__ import annotations

from typing import Any

import strawberry
from graphql import GraphQLError
from strawberry.tools import merge_types
from strawberry.types import ExecutionContext

from tomateto._stubs.errors import DomainError
from tomateto.presentation.graphql.social.collection_mutation_resolver import CollectionMutation
from tomateto.presentation.graphql.social.collection_query_resolver import CollectionQuery
from tomateto.presentation.graphql.social.like_mutation_resolver import LikeMutation
from tomateto.presentation.graphql.social.profile_query_resolver import ProfileQuery


class _SocialSchema(strawberry.Schema):
    """Ánh xạ `DomainError` sang `extensions` chuẩn DOC 5.2-A §6 khi thực thi GraphQL."""

    def process_errors(
        self,
        errors: list[GraphQLError],
        execution_context: ExecutionContext | None = None,
    ) -> None:
        for error in errors:
            original = error.original_error
            if isinstance(original, DomainError):
                extensions: dict[str, Any] = {"code": original.code}
                if original.field_errors:
                    extensions["fieldErrors"] = [
                        {
                            "field": fe.field,
                            "code": fe.code,
                            "message": fe.message,
                        }
                        for fe in original.field_errors
                    ]
                error.extensions = extensions
        super().process_errors(errors, execution_context=execution_context)


def build_social_schema() -> strawberry.Schema:
    """Dựng schema Strawberry gộp Query (`ProfileQuery`, `CollectionQuery`) và Mutation."""
    query_type = merge_types("Query", (ProfileQuery, CollectionQuery))
    mutation_type = merge_types("Mutation", (LikeMutation, CollectionMutation))
    return _SocialSchema(query=query_type, mutation=mutation_type)
