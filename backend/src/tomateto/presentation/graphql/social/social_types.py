"""Kiểu GraphQL cho S9.1 (Like) và S9.2 (Collection), dùng chung kiểu bài với coder2."""

from __future__ import annotations

from typing import cast

import strawberry
from sqlalchemy.orm import Session

from tomateto.business.post.post_summary_builder import PostSummary as PostSummaryData
from tomateto.domain.social.collection import Collection as CollectionEntity
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.social.post_types import (
    PageInfo,
    PageInput,
    PostSummary,
    PostSummaryConnection,
    PostSummaryEdge,
)
from tomateto.service_kit.domain_errors import FieldError, ValidationError

__all__ = [
    "Collection",
    "CollectionConnection",
    "CollectionEdge",
    "CollectionInput",
    "LikeState",
    "PageInfo",
    "PageInput",
    "PostSummary",
    "PostSummaryConnection",
    "PostSummaryEdge",
    "RenameCollectionInput",
    "SaveState",
    "SuccessPayload",
    "parse_int_id",
    "session_from_context",
    "to_graphql_collection",
    "to_graphql_post_summary",
]


@strawberry.type
class LikeState:
    post_id: strawberry.ID
    liked: bool
    like_count: int


@strawberry.type
class SaveState:
    saved: bool
    collection_id: strawberry.ID | None


@strawberry.type
class Collection:
    id: strawberry.ID
    name: str
    is_default: bool
    item_count: int


@strawberry.type
class CollectionEdge:
    cursor: str
    node: Collection


@strawberry.type
class CollectionConnection:
    edges: list[CollectionEdge]
    page_info: PageInfo


@strawberry.type
class SuccessPayload:
    success: bool


@strawberry.input
class CollectionInput:
    name: str


@strawberry.input
class RenameCollectionInput:
    collection_id: strawberry.ID
    name: str


def session_from_context(context: RequestContext) -> Session:
    """Lấy SQLAlchemy `Session` từ `context.scope` (cùng quy ước với `block_filter_context`)."""
    return cast(Session, context.scope.session)  # type: ignore[attr-defined]


def parse_int_id(raw: strawberry.ID, field: str) -> int:
    """Chuyển `strawberry.ID` sang số nguyên dương; sai định dạng → `VALIDATION_FAILED`."""
    try:
        value = int(str(raw))
    except ValueError as exc:
        raise ValidationError(
            f"Giá trị {field} không hợp lệ.",
            field_errors=(
                FieldError(
                    field=field, code="INVALID_ID", message=f"Giá trị {field} không hợp lệ."
                ),
            ),
        ) from exc
    if value <= 0:
        raise ValidationError(
            f"Giá trị {field} không hợp lệ.",
            field_errors=(
                FieldError(
                    field=field, code="INVALID_ID", message=f"Giá trị {field} không hợp lệ."
                ),
            ),
        )
    return value


def to_graphql_post_summary(item: PostSummaryData) -> PostSummary:
    """Chuyển DTO `PostSummary` tầng business sang kiểu GraphQL `PostSummary`."""
    return PostSummary(
        post_id=strawberry.ID(str(item.post_id)),
        author_id=strawberry.ID(str(item.author_id)),
        author_display_name=item.author_display_name,
        caption_excerpt=item.caption_excerpt,
        first_image_url=item.first_image_url,
        like_count=item.like_count,
        comment_count=item.comment_count,
        liked_by_me=item.liked_by_me,
        saved_by_me=item.saved_by_me,
        created_at=item.created_at,
    )


def to_graphql_collection(collection: CollectionEntity, item_count: int) -> Collection:
    """Chuyển thực thể `Collection` sang kiểu GraphQL `Collection`."""
    return Collection(
        id=strawberry.ID(str(collection.id)),
        name=collection.name,
        is_default=collection.is_default,
        item_count=item_count,
    )
