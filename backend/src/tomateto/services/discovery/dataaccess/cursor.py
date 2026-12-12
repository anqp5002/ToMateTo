"""Bind the shared chronological cursor to an assistant owner and session."""

import base64
import binascii
import json
from datetime import datetime

from tomateto.service_kit.errors import FieldError, ValidationError
from tomateto.service_kit.pagination import CursorPayload
from tomateto.service_kit.pagination import StubCursorCodec as CursorCodec


class AssistantCursorCodec:
    """Wrap the shared timestamp/id cursor with its assistant query scope."""

    @staticmethod
    def encode(created_at: datetime, item_id: int, *, scope: str) -> str:
        payload = {"scope": scope, "cursor": CursorCodec.encode(created_at, item_id)}
        return base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode()
        ).decode()

    @staticmethod
    def decode(cursor: str, *, scope: str) -> CursorPayload:
        try:
            if not cursor or len(cursor) > 4096:
                raise ValueError("Invalid cursor size")
            payload = json.loads(
                base64.b64decode(cursor.encode("ascii"), altchars=b"-_", validate=True)
            )
            if not isinstance(payload, dict) or payload.get("scope") != scope:
                raise ValueError("Invalid cursor scope")
            inner = payload.get("cursor")
            if not isinstance(inner, str):
                raise ValueError("Invalid inner cursor")
            return CursorCodec.decode(inner)
        except (ValueError, TypeError, UnicodeError, binascii.Error):
            message = "Không thể tải trang tiếp. Vui lòng tải lại."
            raise ValidationError(
                message, field_errors=(FieldError("page.after", "CURSOR_INVALID", message),)
            ) from None
