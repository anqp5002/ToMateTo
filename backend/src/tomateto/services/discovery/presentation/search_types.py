"""GraphQL search result types from DOC 5.2-A.

Type dùng chung (Post, PublicUser, Recipe, PageInfo…) được import từ
`presentation/graphql/common_types.py`; module này chỉ giữ các type riêng của
tìm kiếm để tầng business tiếp tục import `Post` từ đây.
"""

from enum import Enum

import strawberry

from tomateto.service_kit.common_types import (
    Cursor,
    PageInfo,
    Post,
    PostImage,
    PriceRange,
    PublicUser,
    Recipe,
    Restaurant,
)
from tomateto.services.discovery.presentation.discovery_common import Dish


@strawberry.enum
class SearchType(Enum):
    DISH = "DISH"
    RESTAURANT = "RESTAURANT"
    POST = "POST"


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


__all__ = [
    "Cursor",
    "Dish",
    "PageInfo",
    "Post",
    "PostImage",
    "PriceRange",
    "PublicUser",
    "Recipe",
    "Restaurant",
    "SearchConnection",
    "SearchEdge",
    "SearchResult",
    "SearchType",
    "User",
]

#: Bí danh cũ cho adapter của Discovery đang dựng `Post.author`; type GraphQL thật
#: vẫn là `PublicUser` (TRA_LOI_T1), `User` không còn xuất hiện trong SDL.
User = PublicUser
