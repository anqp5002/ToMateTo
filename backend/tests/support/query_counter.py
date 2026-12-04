"""Đếm câu SQL thật gửi tới PostgreSQL trong một khối lệnh (đo NFR-11 / TC-BE-1303, 1404, 1405).

Dùng: `with count_queries(db_connection) as log: ...` rồi `log.count`,
`log.matching("likes")`. Chỉ đếm câu do khối lệnh phát ra; không đếm SAVEPOINT.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, event


@dataclass
class QueryLog:
    statements: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.statements)

    def matching(self, fragment: str) -> list[str]:
        """Các câu SQL có chứa `fragment` (không phân biệt hoa thường)."""
        needle = fragment.lower()
        return [statement for statement in self.statements if needle in statement.lower()]


@contextmanager
def count_queries(connection: Connection) -> Iterator[QueryLog]:
    log = QueryLog()
    engine = connection.engine

    def _record(*args: Any) -> None:
        statement = str(args[2])
        if statement.upper().startswith(("SAVEPOINT", "RELEASE SAVEPOINT", "ROLLBACK TO")):
            return
        log.statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield log
    finally:
        event.remove(engine, "before_cursor_execute", _record)
