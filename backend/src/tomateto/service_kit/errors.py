"""Một ErrorMapper cho toàn bộ GraphQL (TASK_T1 #2).

Gộp cây lỗi `tomateto.service_kit.domain_errors.DomainError` (Discovery/Social) và
`tomateto.service_kit.exceptions.DomainError` (Content) về cùng hợp đồng
`extensions.code` / `fieldErrors` / `retryAfterSeconds` của DOC 5.2-A §6.
Lỗi không thuộc miền (kể cả lỗi CSDL) luôn bị thay bằng `INTERNAL_ERROR`
với thông điệp an toàn; mã lỗi giữ nguyên như từng nhóm đang trả.
"""

from typing import Any

from graphql import GraphQLError

from tomateto.service_kit import domain_errors as stub_errors
from tomateto.service_kit import exceptions as shared_errors


def _field_errors(errors: Any) -> list[dict[str, str]]:
    return [{"field": item.field, "code": item.code, "message": item.message} for item in errors]


def _stub_extensions(error: stub_errors.DomainError) -> dict[str, Any]:
    extensions: dict[str, Any] = {"code": error.code}
    if error.detail_code is not None:
        extensions["detailCode"] = error.detail_code
    if error.field_errors:
        extensions["fieldErrors"] = _field_errors(error.field_errors)
    return extensions


def _shared_extensions(error: shared_errors.DomainError) -> dict[str, Any]:
    extensions: dict[str, Any] = {"code": error.code}
    if error.detail_code is not None:
        extensions["detailCode"] = error.detail_code
    if error.field_errors:
        extensions["fieldErrors"] = _field_errors(error.field_errors)
    if error.retry_after_seconds is not None:
        extensions["retryAfterSeconds"] = error.retry_after_seconds
    return extensions


class ErrorMapper:
    """Ánh xạ lỗi miền của cả hai cây sang lỗi GraphQL an toàn, mã cố định."""

    def to_graphql_error(self, error: Exception) -> GraphQLError:
        if isinstance(error, stub_errors.DomainError):
            return GraphQLError(error.message, extensions=_stub_extensions(error))
        if isinstance(error, shared_errors.DomainError):
            return GraphQLError(error.safe_message, extensions=_shared_extensions(error))
        safe = shared_errors.SystemError()
        return GraphQLError(safe.safe_message, extensions={"code": safe.code})

    def to_safe_error(self, error: Exception) -> tuple[str, dict[str, Any]]:
        """Thông điệp + extensions an toàn (cho handler HTTP của media)."""
        mapped = self.to_graphql_error(error)
        return mapped.message, dict(mapped.extensions or {})
