"""Các kiểu GraphQL chia sẻ cho hồ sơ và bài tóm tắt.

Type dùng chung (PageInfo, PageInput) import từ `common_types.py` theo
TRA_LOI_T1 để schema gốc không có hai định nghĩa trùng tên.
"""

from datetime import datetime

import strawberry

from tomateto.presentation.graphql.common_types import PageInfo, PageInput

__all__ = [
    "PageInfo",
    "PageInput",
    "PostSummary",
    "PostSummaryConnection",
    "PostSummaryEdge",
    "Profile",
]


@strawberry.type
class PostSummary:
    post_id: strawberry.ID
    author_id: strawberry.ID
    author_display_name: str | None
    caption_excerpt: str | None
    first_image_url: str | None
    like_count: int
    comment_count: int
    liked_by_me: bool
    saved_by_me: bool
    created_at: datetime


@strawberry.type
class PostSummaryEdge:
    cursor: str
    node: PostSummary


@strawberry.type
class PostSummaryConnection:
    edges: list[PostSummaryEdge]
    page_info: PageInfo


@strawberry.type
class Profile:
    id: strawberry.ID
    username: str | None
    display_name: str | None
    bio: str | None
    avatar_url: str | None
    visible_fields: list[str]
    post_count: int | None
    follower_count: int | None
    following_count: int | None
    is_following: bool | None
