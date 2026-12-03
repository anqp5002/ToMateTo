"""Map domain failures to the common, safe GraphQL error contract."""

from graphql import GraphQLError

from tomateto._stubs.errors import DomainError, SystemError


class ErrorMapper:
    """Avoid exposing internal database or integration details to clients."""

    def to_graphql_error(self, error: Exception) -> GraphQLError:
        safe = error if isinstance(error, DomainError) else SystemError("Lỗi hệ thống.")
        extensions: dict[str, object] = {"code": safe.code}
        if safe.field_errors:
            extensions["fieldErrors"] = [
                {"field": item.field, "code": item.code, "message": item.message}
                for item in safe.field_errors
            ]
        return GraphQLError(safe.message, extensions=extensions)
