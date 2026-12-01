"""Shared GraphQL values required by the discovery and assistant contracts."""

from typing import TYPE_CHECKING, NewType

import strawberry

if TYPE_CHECKING:
    Cursor = NewType("Cursor", str)
else:
    Cursor = strawberry.scalar(
        NewType("Cursor", str), name="Cursor", serialize=str, parse_value=str
    )


@strawberry.input
class PageInput:
    first: int | None = 10
    after: Cursor | None = None


@strawberry.type
class PageInfo:
    end_cursor: Cursor | None
    has_next_page: bool


@strawberry.type
class Recipe:
    ingredients: list[str] | None
    instructions: list[str] | None


@strawberry.type
class Dish:
    id: strawberry.ID
    name: str
