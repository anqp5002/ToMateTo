"""Opaque keysets for discovery rankings, bound to the active query or run.

Chronological cursors continue to use the common CursorCodec. These rankings
need additional score and run fields that the common codec cannot represent.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from tomateto.service_kit.domain_errors import FieldError, ValidationError


@dataclass(frozen=True)
class SearchCursor:
    relevance: int
    type_rank: int
    item_id: int


@dataclass(frozen=True)
class TrendingCursor:
    run_id: int
    score: Decimal
    target_id: int


def _invalid_cursor() -> ValidationError:
    message = "Không thể tải trang tiếp. Vui lòng tải lại."
    return ValidationError(
        message, field_errors=(FieldError("page.after", "CURSOR_INVALID", message),)
    )


class RankedCursorCodec:
    """Encode only the score-ordered keys used by search and trending."""

    def encode_search(self, relevance: int, type_rank: int, item_id: int, *, scope: str) -> str:
        return self._encode("SEARCH", [relevance, type_rank, item_id], scope)

    def encode_trending(self, run_id: int, score: Decimal, target_id: int, *, scope: str) -> str:
        if not score.is_finite():
            raise _invalid_cursor()
        return self._encode("TRENDING", [run_id, str(score), target_id], scope)

    def decode(
        self,
        cursor: str,
        kind: Literal["SEARCH", "TRENDING"],
        *,
        run_id: int | None = None,
        scope: str,
    ) -> SearchCursor | TrendingCursor:
        try:
            if not cursor or len(cursor) > 4096:
                raise ValueError("Invalid size")
            raw = base64.b64decode(cursor.encode("ascii"), altchars=b"-_", validate=True)
            payload = json.loads(raw)
            if (
                not isinstance(payload, dict)
                or payload.get("v") != 1
                or payload.get("kind") != kind
                or payload.get("scope") != scope
            ):
                raise ValueError("Cursor context differs")
            key = payload["key"]
            if not isinstance(key, list) or len(key) != 3:
                raise ValueError("Invalid key")
            if kind == "SEARCH":
                if not all(type(value) is int for value in key):
                    raise ValueError("Invalid search key")
                if key[0] not in (1, 2, 3) or key[1] not in (1, 2, 3) or key[2] <= 0:
                    raise ValueError("Invalid search rank")
                return SearchCursor(*key)
            if type(key[0]) is not int or type(key[2]) is not int or not isinstance(key[1], str):
                raise ValueError("Invalid trending key")
            score = Decimal(key[1])
            if (
                not score.is_finite()
                or key[0] <= 0
                or key[2] <= 0
                or (run_id is not None and key[0] != run_id)
            ):
                raise ValueError("Invalid score or run")
            return TrendingCursor(key[0], score, key[2])
        except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, InvalidOperation):
            raise _invalid_cursor() from None

    @staticmethod
    def _encode(kind: str, values: list[object], scope: str) -> str:
        payload = {"v": 1, "kind": kind, "scope": scope, "key": values}
        return base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode()
        ).decode()
