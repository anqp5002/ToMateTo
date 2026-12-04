"""Root GraphQL schema: one `Query`/`Mutation` for every S9 group.

`QUERY_PARTS` / `MUTATION_PARTS` are the extension points: Identity adds its
types to these lists in the next round without touching this module. The
schema runs synchronous resolvers in a thread pool and maps both error trees
through the shared `ErrorMapper` (DOC 5.2-A §6).
"""

from collections.abc import Iterable
from typing import Any

import strawberry
from fastapi.concurrency import run_in_threadpool
from graphql import GraphQLError
from strawberry.tools import merge_types
from strawberry.types import ExecutionContext
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.presentation.content_graphql import ContentMutation, ContentQuery
from tomateto.presentation.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.presentation.graphql.discovery.search import SearchQuery
from tomateto.presentation.graphql.discovery.trending import TrendingQuery
from tomateto.presentation.graphql.errors import ErrorMapper
from tomateto.presentation.graphql.social.collection_mutation_resolver import CollectionMutation
from tomateto.presentation.graphql.social.collection_query_resolver import CollectionQuery
from tomateto.presentation.graphql.social.like_mutation_resolver import LikeMutation
from tomateto.presentation.graphql.social.profile_query_resolver import ProfileQuery

#: Các mảnh Query gộp vào schema gốc; Identity (đợt 2) append vào đây.
QUERY_PARTS: list[type] = [
    SearchQuery,
    TrendingQuery,
    AssistantQuery,
    ProfileQuery,
    CollectionQuery,
    ContentQuery,
]

#: Các mảnh Mutation gộp vào schema gốc; Identity (đợt 2) append vào đây.
MUTATION_PARTS: list[type] = [
    AssistantMutation,
    LikeMutation,
    CollectionMutation,
    ContentMutation,
]

Query = merge_types("Query", tuple(QUERY_PARTS))
Mutation = merge_types("Mutation", tuple(MUTATION_PARTS))


class RootSchema(strawberry.Schema):
    """Threaded execution + một cách map lỗi chung cho cả ba nhóm."""

    def process_errors(
        self,
        errors: list[GraphQLError],
        execution_context: ExecutionContext | None = None,
    ) -> None:
        mapper = ErrorMapper()
        for error in errors:
            original = error.original_error
            # Resolver cũ đã tự map sang GraphQLError; không map lại (sẽ thành INTERNAL_ERROR).
            if original is None or isinstance(original, GraphQLError):
                continue
            mapped = mapper.to_graphql_error(original)
            error.message = mapped.message
            error.extensions = dict(mapped.extensions or {})
        super().process_errors(errors, execution_context=execution_context)

    def execute_sync(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        # 5.2-A §2.3: token sai -> HTTP 200 + errors[].extensions.code = UNAUTHENTICATED.
        auth_error = getattr(context_value, "auth_error", None)
        if auth_error is not None:
            return ExecutionResult(data=None, errors=[ErrorMapper().to_graphql_error(auth_error)])
        return super().execute_sync(
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )

    async def execute(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        return await run_in_threadpool(
            self.execute_sync,
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )


schema = RootSchema(query=Query, mutation=Mutation)
