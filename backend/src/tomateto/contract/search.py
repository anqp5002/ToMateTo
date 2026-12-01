"""GraphQL search result types from DOC 5.2-A."""

from datetime import datetime
from enum import Enum

import strawberry

from tomateto.contract.discovery_common import Cursor, Dish, PageInfo, Recipe


@strawberry.enum
class SearchType(Enum):
    DISH = "DISH"
    RESTAURANT = "RESTAURANT"
    POST = "POST"


@strawberry.enum
class PriceRange(Enum):
    UNDER_50K = "UNDER_50K"
    FROM_50K_TO_100K = "FROM_50K_TO_100K"
    FROM_100K_TO_200K = "FROM_100K_TO_200K"
    ABOVE_200K = "ABOVE_200K"


@strawberry.type
class Restaurant:
    id: strawberry.ID
    name: str
    address: str | None
    latitude: float | None
    longitude: float | None


@strawberry.type
class User:
    id: strawberry.ID
    display_name: str
    avatar_url: str | None


@strawberry.type
class PostImage:
    id: strawberry.ID
    url: str
    position: int


@strawberry.type
class Post:
    id: strawberry.ID
    dish_name: str
    caption: str | None
    images: list[PostImage]
    author: User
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


@strawberry.type
class SearchResult:
    type: SearchType
    dish: Dish | None = None
    restaurant: Restaurant | None = None
    post: Post | None = None


@strawberry.type
class SearchEdge:
    cursor: Cursor
    node: SearchResult


@strawberry.type
class SearchConnection:
    edges: list[SearchEdge]
    page_info: PageInfo
