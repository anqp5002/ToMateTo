"""Page results for discovery repositories; requests use the common PageRequest."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tomateto.service_kit.pagination import StubPageRequest as PageRequest


@dataclass(frozen=True)
class Edge[T]:
    cursor: str
    node: T


@dataclass(frozen=True)
class RepositoryPage[T]:
    edges: list[Edge[T]]
    has_next: bool

    @property
    def items(self) -> list[T]:
        return [edge.node for edge in self.edges]

    @property
    def next_cursor(self) -> str | None:
        return self.edges[-1].cursor if self.edges else None

    @classmethod
    def from_rows(
        cls, rows: Sequence[T], page: PageRequest, cursor_for: Callable[[T], str]
    ) -> "RepositoryPage[T]":
        return cls(
            [Edge(cursor_for(row), row) for row in rows[: page.first]], len(rows) > page.first
        )
