"""Kiểu GraphQL cho S9.1 (Like) và S9.2 (Collection), dùng chung kiểu bài với Content."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar, cast

import strawberry
from sqlalchemy.orm import Session

from tomateto.service_kit.common_types import SuccessPayload as SuccessPayload
from tomateto.service_kit.errors import FieldError, ValidationError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.social.business.post_summary_builder import (
    PostSummary as PostSummaryData,
)
from tomateto.services.social.contracts import (
    PostCardsLookup,
    PostVisibility,
    UserProfileLookup,
)
from tomateto.services.social.domain.collection import Collection as CollectionEntity
from tomateto.services.social.presentation.graphql.post_types import (
    PageInfo,
    PageInput,
    PostSummary,
    PostSummaryConnection,
    PostSummaryEdge,
)

T = TypeVar("T")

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
    "resolve_post_cards_lookup",
    "resolve_post_visibility",
    "resolve_user_profile_lookup",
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


@strawberry.input
class CollectionInput:
    name: str


@strawberry.input
class RenameCollectionInput:
    collection_id: strawberry.ID
    name: str


def session_from_context(context: RequestContext) -> Session:
    """Lấy SQLAlchemy `Session` từ `context.scope`."""
    return cast(Session, cast(Any, context.scope).session)


def _resolve_adapter(
    context: RequestContext,
    scope_attr: str,
    state_factory_attr: str,
) -> Any:
    direct = getattr(context.scope, scope_attr, None)
    if direct is not None:
        return direct
    request = getattr(context, "request", None)
    state = getattr(request, "app", None)
    app_state = getattr(state, "state", None) if state is not None else None
    factory = getattr(app_state, state_factory_attr, None) if app_state is not None else None
    if callable(factory):
        typed_factory = cast(Callable[[RequestContext], Any], factory)
        return typed_factory(context)
    return None


def resolve_post_visibility(context: RequestContext) -> PostVisibility | None:
    """Resolve `PostVisibility` adapter from `context.scope` or `app.state`."""
    return cast(
        PostVisibility | None,
        _resolve_adapter(context, "post_visibility", "social_post_visibility_factory"),
    )


def resolve_user_profile_lookup(context: RequestContext) -> UserProfileLookup | None:
    """Resolve `UserProfileLookup` adapter from `context.scope` or `app.state`."""
    return cast(
        UserProfileLookup | None,
        _resolve_adapter(context, "user_profile_lookup", "social_user_profile_lookup_factory"),
    )


def resolve_post_cards_lookup(context: RequestContext) -> PostCardsLookup | None:
    """Resolve `PostCardsLookup` adapter from `context.scope` or `app.state`."""
    return cast(
        PostCardsLookup | None,
        _resolve_adapter(context, "post_cards_lookup", "social_post_cards_lookup_factory"),
    )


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
