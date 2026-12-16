"""Bộ type GraphQL dùng chung cho Discovery, Social và Content (TRA_LOI_T1).

Theo DOC 5.2-A và O4: `Post.author` là `PublicUser` (allowlist, `displayName`
nullable); `User` chỉ dùng cho tài khoản của chính mình (Identity, đợt 2).
`Cursor` là scalar nhưng ở mức type vẫn là chuỗi, nên resolver cũ truyền
`str`/`None` không cần sửa.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, NewType

import strawberry

if TYPE_CHECKING:
    # Mypy thấy con trỏ là chuỗi; scalar thật chỉ dựng ở nhánh runtime.
    Cursor = str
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
class PublicUser:
    """Tác giả/actor công khai, chỉ các trường trong `public_profile_fields`."""

    id: strawberry.ID
    display_name: str | None
    avatar_url: str | None


@strawberry.type
class User:
    """Tài khoản của chính mình (AuthPayload của Identity, đợt 2)."""

    id: strawberry.ID
    display_name: str
    avatar_url: str | None


@strawberry.type
class SuccessPayload:
    success: bool


@strawberry.enum
class PriceRange(StrEnum):
    UNDER_50K = "UNDER_50K"
    FROM_50K_TO_100K = "FROM_50K_TO_100K"
    FROM_100K_TO_200K = "FROM_100K_TO_200K"
    ABOVE_200K = "ABOVE_200K"


@strawberry.type
class PostImage:
    id: strawberry.ID
    url: str
    position: int


@strawberry.type
class Restaurant:
    id: strawberry.ID
    name: str
    address: str | None
    latitude: float | None
    longitude: float | None


@strawberry.type
class Post:
    id: strawberry.ID
    dish_name: str
    caption: str | None
    images: list[PostImage]
    author: PublicUser
    price_range: PriceRange | None
    address: str | None
    restaurant: Restaurant | None
    recipe: Recipe | None
    feeling: str | None
    latitude: float | None
    longitude: float | None
    like_count: int
    is_liked_by_viewer: bool | None
    is_saved_by_viewer: bool | None
    created_at: datetime
    updated_at: datetime
