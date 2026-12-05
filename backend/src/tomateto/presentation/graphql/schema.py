"""Root GraphQL schema: one `Query`/`Mutation` for every S9 group.

`QUERY_PARTS` / `MUTATION_PARTS` are the extension points: each group adds its
types to these lists without touching this module. The schema runs synchronous
resolvers in a thread pool and maps both error trees through the shared
`ErrorMapper` (DOC 5.2-A §6).

A bad token normally fails the whole request (5.2-A §2.3). Operations that do
not need a session (registration, login, logout, and recovery) are exempt: a
stale header must not block them, and logout remains idempotent.
"""

from collections.abc import Iterable
from typing import Any

import strawberry
from fastapi.concurrency import run_in_threadpool
from graphql import GraphQLError, parse
from graphql.language import FieldNode, FragmentDefinitionNode, OperationDefinitionNode
from graphql.utilities import get_operation_ast
from strawberry.tools import merge_types
from strawberry.types import ExecutionContext
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.presentation.content_graphql import ContentMutation, ContentQuery
from tomateto.presentation.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.presentation.graphql.auth import AuthMutation, AuthQuery
from tomateto.presentation.graphql.discovery.search import SearchQuery
from tomateto.presentation.graphql.discovery.trending import TrendingQuery
from tomateto.presentation.graphql.errors import ErrorMapper
from tomateto.presentation.graphql.recovery import RecoveryMutation
from tomateto.presentation.graphql.social.collection_mutation_resolver import CollectionMutation
from tomateto.presentation.graphql.social.collection_query_resolver import CollectionQuery
from tomateto.presentation.graphql.social.like_mutation_resolver import LikeMutation
from tomateto.presentation.graphql.social.profile_query_resolver import ProfileQuery

#: Các mảnh Query gộp vào schema gốc.
QUERY_PARTS: list[type] = [
    SearchQuery,
    TrendingQuery,
    AssistantQuery,
    ProfileQuery,
    CollectionQuery,
    ContentQuery,
    AuthQuery,
]

#: Các mảnh Mutation gộp vào schema gốc.
MUTATION_PARTS: list[type] = [
    AssistantMutation,
    LikeMutation,
    CollectionMutation,
    ContentMutation,
    AuthMutation,
    RecoveryMutation,
]

#: Thao tác không cần phiên: token cũ/hỏng trong header không được chặn chúng.
AUTH_TOLERANT_FIELDS: frozenset[str] = frozenset(
    {
        "register",
        "registrationUsernameAvailable",
        "verifyRegistration",
        "login",
        "refreshSession",
        "logout",
        "requestPasswordReset",
        "resendResetOtp",
        "verifyPasswordResetOtp",
        "resetPassword",
    }
)

Query = merge_types("Query", tuple(QUERY_PARTS))
Mutation = merge_types("Mutation", tuple(MUTATION_PARTS))


def root_field_names(query: str | None, operation_name: str | None) -> set[str] | None:
    """Tên trường gốc của operation (đã bung fragment); `None` nếu không đọc được."""
    if not query:
        return None
    try:
        document = parse(query)
    except GraphQLError:
        return None
    operation = get_operation_ast(document, operation_name)
    if not isinstance(operation, OperationDefinitionNode):
        return None
    fragments = {
        definition.name.value: definition
        for definition in document.definitions
        if isinstance(definition, FragmentDefinitionNode)
    }

    def collect(selections: tuple[Any, ...], seen: set[str]) -> set[str]:
        names: set[str] = set()
        for selection in selections:
            if isinstance(selection, FieldNode):
                names.add(selection.name.value)
            elif selection.kind == "inline_fragment":
                names |= collect(tuple(selection.selection_set.selections), seen)
            elif selection.kind == "fragment_spread":
                target = fragments.get(selection.name.value)
                if target is not None and selection.name.value not in seen:
                    seen.add(selection.name.value)
                    names |= collect(tuple(target.selection_set.selections), seen)
        return names

    return collect(tuple(operation.selection_set.selections), set())


def _needs_session(query: str | None, operation_name: str | None) -> bool:
    names = root_field_names(query, operation_name)
    if not names:
        return True
    return not names <= AUTH_TOLERANT_FIELDS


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
        if auth_error is not None and _needs_session(query, operation_name):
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
