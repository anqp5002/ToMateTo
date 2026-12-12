"""Contract errors and unified ErrorMapper for GraphQL and REST routes.

Preserves both existing error trees (`DomainError` message-first and
`SharedDomainError` code-first) and maps them to DOC 5.2-A §6 / 7.2-A contracts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Final

from graphql import GraphQLError

#: Mười mã `extensions.code` của DOC 5.2-A §6.
VALIDATION_FAILED: Final = "VALIDATION_FAILED"
UNAUTHENTICATED: Final = "UNAUTHENTICATED"
FORBIDDEN: Final = "FORBIDDEN"
NOT_FOUND: Final = "NOT_FOUND"
NOT_AVAILABLE: Final = "NOT_AVAILABLE"
ALREADY_EXISTS: Final = "ALREADY_EXISTS"
CONFLICT: Final = "CONFLICT"
RATE_LIMITED: Final = "RATE_LIMITED"
INTEGRATION_UNAVAILABLE: Final = "INTEGRATION_UNAVAILABLE"
INTERNAL_ERROR: Final = "INTERNAL_ERROR"
PAYLOAD_TOO_LARGE: Final = "PAYLOAD_TOO_LARGE"
UNSUPPORTED_MEDIA_TYPE: Final = "UNSUPPORTED_MEDIA_TYPE"

API_ERROR_CODES: Final[frozenset[str]] = frozenset(
    {
        VALIDATION_FAILED,
        UNAUTHENTICATED,
        FORBIDDEN,
        NOT_FOUND,
        NOT_AVAILABLE,
        ALREADY_EXISTS,
        CONFLICT,
        RATE_LIMITED,
        INTEGRATION_UNAVAILABLE,
        INTERNAL_ERROR,
    }
)

SAFE_MESSAGES: Final[dict[str, str]] = {
    VALIDATION_FAILED: "Vui lòng kiểm tra lại dữ liệu đã nhập.",
    UNAUTHENTICATED: "Phiên đã hết. Vui lòng đăng nhập lại.",
    FORBIDDEN: "Bạn không có quyền thực hiện thao tác này.",
    NOT_AVAILABLE: "Nội dung này không còn khả dụng.",
    NOT_FOUND: "Nội dung này không còn khả dụng.",
    ALREADY_EXISTS: "Nội dung đã tồn tại.",
    CONFLICT: "Nội dung đã thay đổi. Vui lòng tải lại.",
    RATE_LIMITED: "Bạn thao tác quá nhanh. Vui lòng thử lại sau.",
    INTEGRATION_UNAVAILABLE: "Dịch vụ đang bận. Vui lòng thử lại sau.",
    INTERNAL_ERROR: "Hệ thống đang gặp sự cố. Vui lòng thử lại sau.",
    PAYLOAD_TOO_LARGE: "Ảnh vượt 10 MB. Vui lòng chọn ảnh nhỏ hơn.",
    UNSUPPORTED_MEDIA_TYPE: "Không thể tải ảnh. Vui lòng thử lại.",
}


@dataclass(frozen=True, slots=True)
class FieldError:
    """Một phần tử `extensions.fieldErrors` (DOC 5.2-A §6)."""

    field: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"field": self.field, "code": self.code, "message": self.message}


class BaseDomainError(Exception):
    """Common base for both application domain error hierarchies."""


class DomainError(BaseDomainError):
    """Lỗi miền gốc (nhận `message` làm tham số đầu); thông điệp an toàn cho client."""

    default_code: ClassVar[str] = INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        field_errors: tuple[FieldError, ...] = (),
    ) -> None:
        resolved = code or self.default_code
        if resolved not in API_ERROR_CODES:
            raise ValueError(f"Mã lỗi không thuộc hợp đồng API: {resolved!r}")
        super().__init__(message)
        self.message = message
        self.code = resolved
        self.field_errors = field_errors
        self.timestamp = datetime.now(tz=UTC)


class ValidationError(DomainError):
    """Dữ liệu đầu vào sai; có thể kèm `field_errors`."""

    default_code: ClassVar[str] = VALIDATION_FAILED


class BusinessRuleError(DomainError):
    """Vi phạm quy tắc nghiệp vụ: ALREADY_EXISTS, CONFLICT hoặc RATE_LIMITED."""

    default_code: ClassVar[str] = CONFLICT


class AuthorizationError(DomainError):
    """Thiếu xác thực (UNAUTHENTICATED) hoặc thiếu quyền (FORBIDDEN/NOT_AVAILABLE)."""

    default_code: ClassVar[str] = FORBIDDEN


class NotFoundError(DomainError):
    """Tài nguyên không tồn tại."""

    default_code: ClassVar[str] = NOT_FOUND


class IntegrationError(DomainError):
    """Dịch vụ ngoài không khả dụng."""

    default_code: ClassVar[str] = INTEGRATION_UNAVAILABLE


class SystemError(DomainError):
    """Lỗi nội bộ hoặc lỗi CSDL chưa phân loại."""

    default_code: ClassVar[str] = INTERNAL_ERROR


class SharedDomainError(BaseDomainError):
    """Cây lỗi miền code-first dùng chung cho Content và REST media."""

    default_code: ClassVar[str] = INTERNAL_ERROR

    def __init__(
        self,
        code: str | None = None,
        message: str | None = None,
        *,
        field_errors: Sequence[FieldError] = (),
        retry_after_seconds: int | None = None,
    ) -> None:
        self.code = code or self.default_code
        if self.code not in SAFE_MESSAGES:
            raise ValueError("Unknown API error code.")
        if retry_after_seconds is not None and retry_after_seconds < 0:
            raise ValueError("Retry delay must be nonnegative.")
        self.safe_message = message or SAFE_MESSAGES[self.code]
        self.field_errors = tuple(field_errors)
        self.retry_after_seconds = retry_after_seconds
        super().__init__(self.safe_message)


class SharedValidationError(SharedDomainError):
    default_code: ClassVar[str] = VALIDATION_FAILED


class SharedBusinessRuleError(SharedDomainError):
    default_code: ClassVar[str] = CONFLICT


class SharedAuthorizationError(SharedDomainError):
    default_code: ClassVar[str] = FORBIDDEN


class SharedNotFoundError(SharedDomainError):
    default_code: ClassVar[str] = NOT_FOUND


class SharedIntegrationError(SharedDomainError):
    default_code: ClassVar[str] = INTEGRATION_UNAVAILABLE


class SharedSystemError(SharedDomainError):
    default_code: ClassVar[str] = INTERNAL_ERROR


class ErrorMapper:
    """Ánh xạ lỗi miền của cả hai cây sang GraphQL extensions hoặc HTTP REST."""

    _http_status: ClassVar[dict[str, int]] = {
        VALIDATION_FAILED: 400,
        UNAUTHENTICATED: 401,
        FORBIDDEN: 403,
        NOT_FOUND: 404,
        NOT_AVAILABLE: 404,
        ALREADY_EXISTS: 409,
        CONFLICT: 409,
        RATE_LIMITED: 429,
        INTEGRATION_UNAVAILABLE: 503,
        INTERNAL_ERROR: 500,
        PAYLOAD_TOO_LARGE: 413,
        UNSUPPORTED_MEDIA_TYPE: 415,
    }

    def to_graphql_error(self, error: Exception) -> GraphQLError:
        message, extensions = self._extract(error)
        return GraphQLError(message, extensions=extensions)

    def to_safe_error(self, error: Exception) -> tuple[str, dict[str, Any]]:
        """Thông điệp + extensions an toàn (cho handler HTTP của media)."""
        return self._extract(error)

    def to_http_status(self, error: Exception) -> int:
        _, extensions = self._extract(error)
        return self._http_status[str(extensions["code"])]

    def to_http_body(self, error: Exception) -> dict[str, dict[str, Any]]:
        message, extensions = self._extract(error)
        return {"error": {"message": message, **extensions}}

    @staticmethod
    def _extract(error: Exception) -> tuple[str, dict[str, Any]]:
        if isinstance(error, DomainError):
            extensions: dict[str, Any] = {"code": error.code}
            if error.field_errors:
                extensions["fieldErrors"] = [item.as_dict() for item in error.field_errors]
            return error.message, extensions
        if isinstance(error, SharedDomainError):
            shared_ext: dict[str, Any] = {"code": error.code}
            if error.field_errors:
                shared_ext["fieldErrors"] = [item.as_dict() for item in error.field_errors]
            if error.retry_after_seconds is not None:
                shared_ext["retryAfterSeconds"] = error.retry_after_seconds
            return error.safe_message, shared_ext
        safe = SharedSystemError()
        return safe.safe_message, {"code": safe.code}


def map_http_error(status: int, body: Mapping[str, Any]) -> BaseDomainError:
    """Map an internal HTTP error response status and JSON payload to a `DomainError`."""
    code = str(body.get("code") or "")
    detail_code = str(body.get("detailCode") or "")
    message = str(body.get("message") or "")

    if status == 401 or code == UNAUTHENTICATED:
        return AuthorizationError(
            message or "Phiên đăng nhập không hợp lệ.",
            code=UNAUTHENTICATED,
        )
    if status == 403 or code == FORBIDDEN:
        return AuthorizationError(
            message or "Bạn không có quyền thực hiện thao tác này.",
            code=FORBIDDEN,
        )
    if status == 404:
        return NotFoundError(message or "Nội dung này không còn khả dụng.")
    if status == 409:
        resolved_code = code if code in {ALREADY_EXISTS, CONFLICT} else CONFLICT
        return BusinessRuleError(message or "Dữ liệu đã thay đổi.", code=resolved_code)
    if status in {400, 422}:
        field_errors = (
            (FieldError(field="", code=detail_code, message=message or detail_code),)
            if detail_code
            else ()
        )
        return ValidationError(
            message or "Vui lòng kiểm tra lại dữ liệu đã nhập.",
            field_errors=field_errors,
        )
    return IntegrationError(message or "Dịch vụ nội bộ đang bận. Vui lòng thử lại sau.")
