"""Identity GraphQL parts for standalone checks and later core composition."""

import strawberry
from strawberry.tools import merge_types
from strawberry.types import Info

from tomateto._stubs.errors import DomainError
from tomateto.presentation.graphql.context import RequestContext, require_principal
from tomateto.presentation.graphql.social.post_types import Profile
from tomateto.services.identity.auth import AuthMutation, AuthQuery, graphql_error
from tomateto.services.identity.business.profile_service import (
    ProfileMediaPurposeError,
    ProfilePatch,
    ProfileService,
)
from tomateto.services.identity.recovery import RecoveryMutation


@strawberry.input
class UpdateProfileInput:
    display_name: str | None = None
    bio: str | None = strawberry.UNSET
    avatar_upload_id: strawberry.ID | None = None
    cover_upload_id: strawberry.ID | None = None


@strawberry.type
class VisibilityPayload:
    success: bool
    visible_fields: list[str]


def _profiles(context: RequestContext) -> ProfileService:
    if context.request is None:
        raise RuntimeError("Missing profile request context.")
    state = context.request.app.state
    return ProfileService(
        context.scope.session, context.clock, state.identity_publish_event, state.identity_media
    )


@strawberry.type
class ProfileMutation:
    @strawberry.mutation
    def update_profile(
        self, info: Info[RequestContext, None], input: UpdateProfileInput
    ) -> Profile:
        context = info.context
        try:
            owner = require_principal(context)
            user, avatar_url = _profiles(context).update_profile(
                owner.user_id,
                ProfilePatch(
                    display_name=input.display_name,
                    bio=None if input.bio is strawberry.UNSET else input.bio,
                    bio_provided=input.bio is not strawberry.UNSET,
                    avatar_upload_id=input.avatar_upload_id,
                    cover_upload_id=input.cover_upload_id,
                ),
            )
        except ProfileMediaPurposeError as error:
            raise graphql_error(error, "IMAGE_PURPOSE") from None
        except DomainError as error:
            raise graphql_error(error) from None
        return Profile(
            id=strawberry.ID(str(user.id)),
            username=user.username,
            display_name=user.display_name,
            bio=user.bio,
            avatar_url=avatar_url,
            visible_fields=user.public_profile_fields,
            post_count=None,
            follower_count=None,
            following_count=None,
            is_following=None,
        )

    @strawberry.mutation
    def set_profile_visibility(
        self, info: Info[RequestContext, None], fields: list[str]
    ) -> VisibilityPayload:
        context = info.context
        try:
            owner = require_principal(context)
            visible = _profiles(context).set_visibility(owner.user_id, fields)
        except DomainError as error:
            raise graphql_error(error) from None
        return VisibilityPayload(success=True, visible_fields=visible)


QUERY_PARTS = (AuthQuery,)
MUTATION_PARTS = (AuthMutation, RecoveryMutation, ProfileMutation)
schema = strawberry.Schema(
    query=merge_types("Query", QUERY_PARTS),
    mutation=merge_types("Mutation", MUTATION_PARTS),
)
