"""Strawberry Federation subgraph schema for the social service."""

from __future__ import annotations

from weakref import WeakKeyDictionary

import strawberry
from strawberry.dataloader import DataLoader
from strawberry.tools import merge_types
from strawberry.types import Info

from tomateto.service_kit.federation_sdl import subgraph_sdl
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.http_principal import SubgraphSchema
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.graphql_parts import MUTATION as SOCIAL_MUTATION
from tomateto.services.social.graphql_parts import QUERY as SOCIAL_QUERY
from tomateto.services.social.presentation.graphql.social_types import session_from_context

_POST_LOADERS: WeakKeyDictionary[RequestContext, DataLoader[strawberry.ID, Post]] = (
    WeakKeyDictionary()
)


def _parse_post_id(raw_id: strawberry.ID) -> int | None:
    try:
        parsed = int(str(raw_id))
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def get_post_engagement_loader(context: RequestContext) -> DataLoader[strawberry.ID, Post]:
    """Return the per-request batch `DataLoader` for federated `Post` fields."""
    existing = _POST_LOADERS.get(context)
    if existing is not None:
        return existing

    async def _load_batch(ids: list[strawberry.ID]) -> list[Post]:
        parsed_ids = [_parse_post_id(raw_id) for raw_id in ids]
        unique_post_ids = list(dict.fromkeys(pid for pid in parsed_ids if pid is not None))
        if not unique_post_ids:
            return [Post(id=raw_id) for raw_id in ids]

        try:
            session = session_from_context(context)
        except AttributeError:
            return [Post(id=raw_id) for raw_id in ids]

        viewer_id = context.principal.user_id if context.principal is not None else None
        likes = LikeRepository(session)
        counts = likes.counts_by_post(unique_post_ids)

        if viewer_id is None:
            return [
                Post(
                    id=raw_id,
                    like_count=counts.get(pid, 0) if pid is not None else 0,
                    is_liked_by_viewer=None,
                    is_saved_by_viewer=None,
                )
                for raw_id, pid in zip(ids, parsed_ids, strict=True)
            ]

        collections = CollectionRepository(session)
        liked_ids = likes.liked_by_user(viewer_id, unique_post_ids)
        saved_ids = collections.saved_by_user(viewer_id, unique_post_ids)
        return [
            Post(
                id=raw_id,
                like_count=counts.get(pid, 0) if pid is not None else 0,
                is_liked_by_viewer=(pid in liked_ids) if pid is not None else None,
                is_saved_by_viewer=(pid in saved_ids) if pid is not None else None,
            )
            for raw_id, pid in zip(ids, parsed_ids, strict=True)
        ]

    loader: DataLoader[strawberry.ID, Post] = DataLoader(load_fn=_load_batch)
    _POST_LOADERS[context] = loader
    return loader


@strawberry.federation.type(keys=["id"], extend=True)
class Post:
    """Social engagement fields extending the federated ``Post`` entity."""

    id: strawberry.ID = strawberry.federation.field(external=True)
    like_count: int = 0
    is_liked_by_viewer: bool | None = None
    is_saved_by_viewer: bool | None = None

    @classmethod
    async def resolve_reference(
        cls,
        id: strawberry.ID,
        info: Info[RequestContext, None],
    ) -> Post:
        """Resolve social engagement fields for a ``Post`` reference via batch DataLoader."""
        return await get_post_engagement_loader(info.context).load(id)


Query = merge_types("Query", tuple(SOCIAL_QUERY))
Mutation = merge_types("Mutation", tuple(SOCIAL_MUTATION))

schema = SubgraphSchema(
    query=Query,
    mutation=Mutation,
    types=[Post],
    enable_federation_2=True,
)


def export_sdl() -> str:
    """Return the Strawberry Federation SDL for the social subgraph."""
    return subgraph_sdl(schema)


__all__ = ["Mutation", "Post", "Query", "export_sdl", "get_post_engagement_loader", "schema"]
