"""Resolver GraphQL cho mutation thích bài viết (`setLike`, WP43-S9.1)."""

from __future__ import annotations

import strawberry
from strawberry.types import Info

from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.social.social_interaction_service import SocialInteractionService
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository
from tomateto.dataaccess.social.notification_repository import NotificationRepository
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.social.block_filter_context import block_filter_for
from tomateto.presentation.graphql.social.social_types import (
    LikeState,
    parse_int_id,
    session_from_context,
)
from tomateto.service_kit.transaction import TransactionManager


def build_interaction_service(context: RequestContext) -> SocialInteractionService:
    """Dựng `SocialInteractionService` dùng chung session và `BlockFilter` của request."""
    session = session_from_context(context)
    return SocialInteractionService(
        session=session,
        transaction=TransactionManager(session),
        policy=WriteAuthorizationPolicy(),
        posts=SocialPostRepository(session),
        likes=LikeRepository(session),
        notifications=NotificationRepository(session),
        collections=CollectionRepository(session),
        block_filter=block_filter_for(context),
        clock=context.clock,
    )


@strawberry.type
class LikeMutation:
    """Mutation thích / bỏ thích bài viết (mỏng: chỉ kiểm input và gọi service)."""

    @strawberry.mutation
    def set_like(
        self,
        info: Info[RequestContext, None],
        post_id: strawberry.ID,
        liked: bool,
    ) -> LikeState:
        service = build_interaction_service(info.context)
        result = service.set_like(
            parse_int_id(post_id, "postId"),
            liked,
            info.context.principal,
        )
        return LikeState(
            post_id=strawberry.ID(str(result.post_id)),
            liked=result.liked,
            like_count=result.like_count,
        )
