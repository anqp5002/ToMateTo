"""Shared synchronous resolver execution and GraphQL error mapping."""

from collections.abc import Iterable
from typing import Any

import strawberry
from fastapi.concurrency import run_in_threadpool
from graphql import GraphQLError
from strawberry.types import ExecutionContext
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.service_kit.errors import ErrorMapper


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
