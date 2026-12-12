"""Strawberry Federation subgraph schema for the social service."""

from __future__ import annotations

import strawberry
from strawberry.printer import print_schema
from strawberry.tools import merge_types
from strawberry.types import Info

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.graphql_parts import MUTATION as SOCIAL_MUTATION
from tomateto.services.social.graphql_parts import QUERY as SOCIAL_QUERY
from tomateto.services.social.presentation.graphql.social_types import session_from_context


@strawberry.federation.type(keys=["id"], extend=True)
class Post:
    """Social engagement fields extending the federated ``Post`` entity."""

    id: strawberry.ID = strawberry.federation.field(external=True)
    like_count: int = 0
    is_liked_by_viewer: bool | None = None
    is_saved_by_viewer: bool | None = None

    @classmethod
    def resolve_reference(
        cls,
        id: strawberry.ID,
        info: Info[RequestContext, None],
    ) -> Post:
        """Resolve social engagement fields for a ``Post`` entity reference."""
        context = info.context
        viewer_id = context.principal.user_id if context.principal is not None else None
        try:
            post_id = int(str(id))
        except ValueError:
            return cls(id=id)

        try:
            session = session_from_context(context)
        except AttributeError:
            return cls(id=id)

        likes = LikeRepository(session)
        collections = CollectionRepository(session)
        like_count = likes.counts_by_post([post_id]).get(post_id, 0)
        if viewer_id is None:
            return cls(
                id=id,
                like_count=like_count,
                is_liked_by_viewer=None,
                is_saved_by_viewer=None,
            )

        liked_ids = likes.liked_by_user(viewer_id, [post_id])
        saved_ids = collections.saved_by_user(viewer_id, [post_id])
        return cls(
            id=id,
            like_count=like_count,
            is_liked_by_viewer=post_id in liked_ids,
            is_saved_by_viewer=post_id in saved_ids,
        )


Query = merge_types("Query", tuple(SOCIAL_QUERY))
Mutation = merge_types("Mutation", tuple(SOCIAL_MUTATION))

schema = strawberry.federation.Schema(
    query=Query,
    mutation=Mutation,
    types=[Post],
    enable_federation_2=True,
)


def export_sdl() -> str:
    """Return the Strawberry Federation SDL for the social subgraph."""
    return print_schema(schema) + "\n"
