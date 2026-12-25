"""Resolver GraphQL cho mutation thích bài viết (`setLike`, WP43-S9.1)."""

from __future__ import annotations

import strawberry
from strawberry.types import Info

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.social_interaction_service import SocialInteractionService
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for
from tomateto.services.social.presentation.graphql.social_types import (
    LikeState,
    parse_int_id,
    resolve_post_visibility,
    session_from_context,
)


def build_interaction_service(context: RequestContext) -> SocialInteractionService:
    """Dựng `SocialInteractionService` dùng chung session và `BlockFilter` của request."""
    session = session_from_context(context)
    post_visibility = resolve_post_visibility(context)
    return SocialInteractionService(
        session=session,
        transaction=TransactionManager(session),
        policy=WriteAuthorizationPolicy(),
        post_visibility=post_visibility or SocialPostRepository(session),
        likes=LikeRepository(session),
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
            request_id=info.context.request_id,
        )
        return LikeState(
            post_id=strawberry.ID(str(result.post_id)),
            liked=result.liked,
            like_count=result.like_count,
        )
