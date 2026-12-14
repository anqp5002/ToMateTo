"""Map service errors to GraphQL extensions or the HTTP upload contract."""

from typing import Any

from graphql import GraphQLError

from tomateto.service_kit.domain_errors import (
    AuthorizationError,
    BusinessRuleError,
    DomainError,
    FieldError,
    IntegrationError,
    NotFoundError,
    SystemError,
    ValidationError,
)

__all__ = [
    "AuthorizationError",
    "BusinessRuleError",
    "DomainError",
    "ErrorMapper",
    "FieldError",
    "IntegrationError",
    "NotFoundError",
    "SystemError",
    "ValidationError",
]


class ErrorMapper:
    _http_status = {
        "VALIDATION_FAILED": 400,
        "UNAUTHENTICATED": 401,
        "FORBIDDEN": 403,
        "NOT_FOUND": 404,
        "NOT_AVAILABLE": 404,
        "ALREADY_EXISTS": 409,
        "CONFLICT": 409,
        "RATE_LIMITED": 429,
        "INTEGRATION_UNAVAILABLE": 503,
        "INTERNAL_ERROR": 500,
        "PAYLOAD_TOO_LARGE": 413,
        "UNSUPPORTED_MEDIA_TYPE": 415,
    }

    def to_graphql_error(self, error: Exception) -> GraphQLError:
        message, extensions = self.to_safe_error(error)
        return GraphQLError(message, extensions=extensions)

    def to_safe_error(self, error: Exception) -> tuple[str, dict[str, Any]]:
        safe = self._safe_error(error)
        return safe.message, self._extensions(safe)

    def to_http_status(self, error: Exception) -> int:
        return self._http_status[self._safe_error(error).code]

    def to_http_body(self, error: Exception) -> dict[str, dict[str, Any]]:
        message, extensions = self.to_safe_error(error)
        return {"error": {"message": message, **extensions}}

    @staticmethod
    def _safe_error(error: Exception) -> DomainError:
        return error if isinstance(error, DomainError) else SystemError()

    @staticmethod
    def _extensions(error: DomainError) -> dict[str, Any]:
        result: dict[str, Any] = {"code": error.code}
        if error.detail_code is not None:
            result["detailCode"] = error.detail_code
        if error.field_errors:
            result["fieldErrors"] = [field.as_dict() for field in error.field_errors]
        if error.retry_after_seconds is not None:
            result["retryAfterSeconds"] = error.retry_after_seconds
        return result
