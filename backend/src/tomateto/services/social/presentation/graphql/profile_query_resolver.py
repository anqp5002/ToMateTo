"""Resolver GraphQL cho hồ sơ và danh sách bài."""

from __future__ import annotations

import strawberry
from strawberry.types import Info

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import (
    StubCursorCodec as CursorCodec,
)
from tomateto.service_kit.pagination import (
    StubPageRequest as PageRequest,
)
from tomateto.services.social.business.profile_query_service import ProfileQueryService
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for
from tomateto.services.social.presentation.graphql.post_types import (
    PageInfo,
    PageInput,
    PostSummary,
    PostSummaryConnection,
    PostSummaryEdge,
    Profile,
)
from tomateto.services.social.presentation.graphql.social_types import (
    parse_int_id,
    resolve_post_cards_lookup,
    resolve_user_profile_lookup,
    session_from_context,
)


def _service(context: RequestContext) -> ProfileQueryService:
    return ProfileQueryService(
        session_from_context(context),
        block_filter_for(context),
        profiles=resolve_user_profile_lookup(context),
        post_cards=resolve_post_cards_lookup(context),
    )


@strawberry.type
class ProfileQuery:
    @strawberry.field
    def profile(self, info: Info[RequestContext, None], user_id: strawberry.ID) -> Profile:
        data = _service(info.context).profile(
            parse_int_id(user_id, "userId"), info.context.principal
        )
        return Profile(
            id=strawberry.ID(str(data.id)),
            username=data.username,
            display_name=data.display_name,
            bio=data.bio,
            avatar_url=data.avatar_url,
            visible_fields=data.visible_fields,
            post_count=data.post_count,
            follower_count=data.follower_count,
            following_count=data.following_count,
            is_following=data.is_following,
        )

    @strawberry.field
    def profile_posts(
        self,
        info: Info[RequestContext, None],
        user_id: strawberry.ID,
        page: PageInput | None = None,
    ) -> PostSummaryConnection:
        request = PageRequest.from_input(page.first, page.after) if page else PageRequest.default()
        result = _service(info.context).profile_posts(
            parse_int_id(user_id, "userId"), request, info.context.principal
        )
        edges = [
            PostSummaryEdge(
                cursor=CursorCodec.encode(p.created_at, p.post_id),
                node=PostSummary(
                    post_id=strawberry.ID(str(p.post_id)),
                    author_id=strawberry.ID(str(p.author_id)),
                    author_display_name=p.author_display_name,
                    caption_excerpt=p.caption_excerpt,
                    first_image_url=p.first_image_url,
                    like_count=p.like_count,
                    comment_count=p.comment_count,
                    liked_by_me=p.liked_by_me,
                    saved_by_me=p.saved_by_me,
                    created_at=p.created_at,
                ),
            )
            for p in result.items
        ]
        return PostSummaryConnection(
            edges=edges,
            page_info=PageInfo(end_cursor=result.end_cursor, has_next_page=result.has_next_page),
        )
