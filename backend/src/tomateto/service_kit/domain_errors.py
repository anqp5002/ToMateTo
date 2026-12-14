"""Cây ngoại lệ miền theo DOC 7.2-A §2: một `DomainError` mang mã hợp đồng, thông
điệp an toàn và `field_errors` tùy chọn; sáu lớp con ứng với sáu nhóm lỗi.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import ClassVar, Final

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


# HTTP upload có thêm hai mã ngoài tập mã GraphQL.
SAFE_MESSAGES: Final = {
    "VALIDATION_FAILED": "Vui lòng kiểm tra lại dữ liệu đã nhập.",
    "UNAUTHENTICATED": "Phiên đã hết. Vui lòng đăng nhập lại.",
    "FORBIDDEN": "Bạn không có quyền thực hiện thao tác này.",
    "NOT_AVAILABLE": "Nội dung này không còn khả dụng.",
    "NOT_FOUND": "Nội dung này không còn khả dụng.",
    "ALREADY_EXISTS": "Nội dung đã tồn tại.",
    "CONFLICT": "Nội dung đã thay đổi. Vui lòng tải lại.",
    "RATE_LIMITED": "Bạn thao tác quá nhanh. Vui lòng thử lại sau.",
    "INTEGRATION_UNAVAILABLE": "Dịch vụ đang bận. Vui lòng thử lại sau.",
    "INTERNAL_ERROR": "Hệ thống đang gặp sự cố. Vui lòng thử lại sau.",
    "PAYLOAD_TOO_LARGE": "Ảnh vượt 10 MB. Vui lòng chọn ảnh nhỏ hơn.",
    "UNSUPPORTED_MEDIA_TYPE": "Không thể tải ảnh. Vui lòng thử lại.",
}


@dataclass(frozen=True, slots=True)
class FieldError:
    """Một phần tử `extensions.fieldErrors` (DOC 5.2-A §6)."""

    field: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


class DomainError(Exception):
    """Lỗi miền gốc; thông điệp phải an toàn để trả cho người dùng."""

    default_code: ClassVar[str] = INTERNAL_ERROR

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        field_errors: Sequence[FieldError] = (),
        retry_after_seconds: int | None = None,
        detail_code: str | None = None,
    ) -> None:
        resolved = code or self.default_code
        if resolved not in SAFE_MESSAGES:
            raise ValueError(f"Mã lỗi không thuộc hợp đồng API: {resolved!r}")
        if retry_after_seconds is not None and retry_after_seconds < 0:
            raise ValueError("Retry delay must be nonnegative.")
        self.message = message or SAFE_MESSAGES[resolved]
        super().__init__(self.message)
        self.retry_after_seconds = retry_after_seconds
        self.code = resolved
        self.field_errors = tuple(field_errors)
        self.detail_code = detail_code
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
