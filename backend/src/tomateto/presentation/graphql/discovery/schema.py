"""Composable schema for the Discovery and Assistant group."""

from collections.abc import Iterable
from typing import Any

import strawberry
from fastapi.concurrency import run_in_threadpool
from strawberry.tools import merge_types
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.presentation.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.presentation.graphql.discovery.nearby import NearbyQuery
from tomateto.presentation.graphql.discovery.random_dish import RandomDishQuery
from tomateto.presentation.graphql.discovery.search import SearchQuery
from tomateto.presentation.graphql.discovery.trending import TrendingQuery

Query = merge_types(
    "Query", (SearchQuery, TrendingQuery, NearbyQuery, RandomDishQuery, AssistantQuery)
)
Mutation = merge_types("Mutation", (AssistantMutation,))


class ThreadedSchema(strawberry.Schema):
    """Run synchronous resolvers outside the event loop; async resolvers need another strategy."""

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


schema = ThreadedSchema(query=Query, mutation=Mutation)
