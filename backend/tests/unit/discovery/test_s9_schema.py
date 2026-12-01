"""The S9 modules compose into one GraphQL schema without a second app."""

from tomateto.presentation.graphql.discovery.schema import schema


def test_s9_schema_combines_trending_and_assistant_operations() -> None:
    result = schema.execute_sync(
        "{ __schema { queryType { fields { name } } mutationType { fields { name } } } }"
    )
    assert result.errors is None and result.data is not None
    query = {field["name"] for field in result.data["__schema"]["queryType"]["fields"]}
    mutation = {field["name"] for field in result.data["__schema"]["mutationType"]["fields"]}
    assert {"search", "trending", "assistantSessions", "assistantHistory"} <= query
    assert {"askAssistant", "retryAssistant"} <= mutation
