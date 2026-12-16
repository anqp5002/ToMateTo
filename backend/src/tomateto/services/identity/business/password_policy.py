"""Bcrypt and server-side rules for issuing new passwords."""

import hashlib
import re
from pathlib import Path
from unicodedata import category

import bcrypt

from tomateto.service_kit.errors import FieldError, ValidationError

NEW_PASSWORD_MIN_LENGTH = 6
_COMMON_PASSWORDS = frozenset(
    {
        "123456789012345",
        "1234567890123456",
        "passwordpassword",
        "password12345678",
        "password123456789",
        "qwertyuiopasdfgh",
        "qwertyuiop123456",
        "letmeinletmeinletmein",
        "iloveyouiloveyou",
        "administrator123",
        "123456789qwerty",
        "123456789abcdef",
        "changemechangeme",
        "adminadminadmin",
        "abc123abc123abc123",
    }
)


class PasswordBlocklist:
    def __init__(self, digests: frozenset[str] = frozenset()) -> None:
        self._digests = digests

    @classmethod
    def from_file(cls, path: str | None) -> "PasswordBlocklist":
        if not path:
            return cls()
        digests = frozenset(
            line.lower() for line in Path(path).read_text(encoding="utf-8").split() if line
        )
        if not digests or any(re.fullmatch(r"[a-f0-9]{64}", value) is None for value in digests):
            raise ValueError("PASSWORD_BLOCKLIST_FILE must contain SHA-256 hex digests.")
        return cls(digests)

    def validate(self, raw: str, field: str) -> None:
        message = f"Dùng ít nhất {NEW_PASSWORD_MIN_LENGTH} ký tự và tối đa 72 byte UTF-8."
        try:
            encoded = raw.encode("utf-8")
        except UnicodeError:
            encoded = b""
        if not encoded or len(raw) < NEW_PASSWORD_MIN_LENGTH or len(encoded) > 72:
            raise ValidationError(
                message, field_errors=(FieldError(field, "PASSWORD_INVALID", message),)
            )
        digest = hashlib.sha256(encoded).hexdigest()
        if raw.casefold() in _COMMON_PASSWORDS or digest in self._digests:
            message = "Mật khẩu quá phổ biến hoặc đã xuất hiện trong danh sách bị lộ."
            raise ValidationError(
                message, field_errors=(FieldError(field, "PASSWORD_BLOCKED", message),)
            )
        if not {"Lu", "Ll"} <= {category(character) for character in raw}:
            message = "Mật khẩu phải có ít nhất một chữ hoa và một chữ thường."
            raise ValidationError(
                message, field_errors=(FieldError(field, "PASSWORD_CASE_REQUIRED", message),)
            )


class PasswordPolicy:
    def validate(self, raw: str) -> None:
        try:
            valid = len(raw) >= 6 and len(raw.encode("utf-8")) <= 72
        except UnicodeError:
            valid = False
        if not valid:
            raise ValidationError(
                "Mật khẩu cần ít nhất 6 ký tự và không vượt quá 72 byte UTF-8.",
                field_errors=(
                    FieldError("password", "PASSWORD_INVALID", "Mật khẩu không hợp lệ."),
                ),
            )

    def hash(self, raw: str) -> str:
        self.validate(raw)
        return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")

    def verify(self, raw: str, stored: str) -> bool:
        try:
            encoded = raw.encode("utf-8")
            if len(raw) < 6 or len(encoded) > 72:
                return False
            return bcrypt.checkpw(encoded, stored.encode("ascii"))
        except (ValueError, UnicodeError):
            return False
