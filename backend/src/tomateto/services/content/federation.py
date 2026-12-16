"""Strawberry Federation subgraph schema for the content service."""

from __future__ import annotations

from datetime import datetime

import strawberry
from strawberry.federation.schema_directives import Key
from strawberry.types import Info

from tomateto.service_kit.common_types import (
    PageInfo,
    PageInput,
    PostImage,
    PriceRange,
    Recipe,
    Restaurant,
)
from tomateto.service_kit.federation_sdl import subgraph_sdl
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import RepositoryPage
from tomateto.services.content.business.post_service import PostLifecycleService
from tomateto.services.content.dataaccess.post_projection import PostProjection, PostView
from tomateto.services.content.presentation.content_graphql import (
    CreateInput,
    DeletePayload,
    FeedMode,
    UpdateInput,
    _author_lookup,
    _block_lookup,
    _clock,
    _excluded_user_ids,
    _feed_service,
    _parse_bigint_id,
    _session,
    _verify,
    _viewer,
    _viewer_state_lookup,
    _write_policy,
    input_value,
    mapped,
    request_page,
)


@strawberry.federation.type(keys=[Key(fields="id", resolvable=False)])
class PublicUser:
    """Identity resolves public fields according to the user's current visibility settings."""

    id: strawberry.ID


@strawberry.federation.type(keys=["id"])
class Post:
    """Federated Post entity owned by the content service."""

    id: strawberry.ID
    dish_name: str
    caption: str | None
    images: list[PostImage]
    author: PublicUser
    price_range: PriceRange | None
    address: str | None
    restaurant: Restaurant | None
    recipe: Recipe | None
    feeling: str | None
    latitude: float | None
    longitude: float | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def resolve_reference(
        cls,
        id: strawberry.ID,
        info: Info[RequestContext, None],
    ) -> Post | None:
        """Resolve a federated ``Post`` reference by its ID."""
        context = info.context
        _verify(context)
        post_id = _parse_bigint_id(id)
        view = _feed_service(context).get_post(
            post_id,
            _viewer(context),
            excluded_user_ids=_excluded_user_ids(context),
        )
        return to_federated_post(view)


def to_federated_post(view: PostView) -> Post:
    """Convert a ``PostView`` projection into the federated ``Post`` type."""
    restaurant = None
    if view.restaurant_id is not None and view.restaurant_name is not None:
        restaurant = Restaurant(
            id=strawberry.ID(str(view.restaurant_id)),
            name=view.restaurant_name,
            address=view.restaurant_address,
            latitude=view.restaurant_latitude,
            longitude=view.restaurant_longitude,
        )
    return Post(
        id=strawberry.ID(str(view.id)),
        dish_name=view.dish_name,
        caption=view.caption,
        images=[
            PostImage(id=strawberry.ID(str(img.id)), url=img.url, position=img.position)
            for img in view.images
        ],
        author=PublicUser(id=strawberry.ID(str(view.user_id))),
        price_range=PriceRange(view.price_range) if view.price_range else None,
        address=view.address,
        restaurant=restaurant,
        recipe=Recipe(ingredients=view.ingredients, instructions=view.instructions),
        feeling=view.feeling,
        latitude=view.latitude,
        longitude=view.longitude,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


@strawberry.type
class PostEdge:
    """Cursor edge for a federated ``Post``."""

    cursor: str
    node: Post


@strawberry.type
class PostConnection:
    """Relay-style connection for federated ``Post`` entities."""

    edges: list[PostEdge]
    page_info: PageInfo


def _to_connection(page: RepositoryPage[PostView]) -> PostConnection:
    return PostConnection(
        edges=[
            PostEdge(cursor=edge.cursor, node=to_federated_post(edge.node)) for edge in page.edges
        ],
        page_info=PageInfo(end_cursor=page.next_cursor, has_next_page=page.has_next),
    )


@strawberry.type(name="Query")
class ContentFederationQuery:
    """Federated Query root for the content subgraph."""

    @strawberry.field
    def feed(
        self, info: Info[RequestContext, None], mode: FeedMode, page: PageInput | None = None
    ) -> PostConnection:
        def execute() -> PostConnection:
            context = info.context
            _verify(context)
            service = _feed_service(context)
            viewer = _viewer(context)
            excluded = _excluded_user_ids(context)
            page_request = request_page(page)
            result = (
                service.latest(page_request, viewer, excluded_user_ids=excluded)
                if mode == FeedMode.LATEST
                else service.trending(page_request, viewer, excluded_user_ids=excluded)
            )
            return _to_connection(result)

        return mapped(execute)

    @strawberry.field
    def my_posts(
        self, info: Info[RequestContext, None], page: PageInput | None = None
    ) -> PostConnection:
        def execute() -> PostConnection:
            context = info.context
            _verify(context)
            return _to_connection(
                _feed_service(context).my_posts(request_page(page), _viewer(context))
            )

        return mapped(execute)

    @strawberry.field
    def post(self, info: Info[RequestContext, None], id: strawberry.ID) -> Post | None:
        def execute() -> Post | None:
            context = info.context
            _verify(context)
            post_id = _parse_bigint_id(id)
            return to_federated_post(
                _feed_service(context).get_post(
                    post_id,
                    _viewer(context),
                    excluded_user_ids=_excluded_user_ids(context),
                )
            )

        return mapped(execute)


@strawberry.type(name="Mutation")
class ContentFederationMutation:
    """Federated Mutation root for the content subgraph."""

    @strawberry.mutation
    def create_post(self, info: Info[RequestContext, None], input: CreateInput) -> Post:
        def execute() -> Post:
            context = info.context
            _verify(context)
            viewer = _viewer(context)
            saved = PostLifecycleService(
                _session(context), _write_policy(context), _clock(context)
            ).create_post(viewer, input_value(input))
            return to_federated_post(_feed_service(context).get_post(saved.id, viewer))

        return mapped(execute)

    @strawberry.mutation
    def update_post(
        self, info: Info[RequestContext, None], id: strawberry.ID, input: UpdateInput
    ) -> Post:
        def execute() -> Post:
            context = info.context
            _verify(context)
            post_id = _parse_bigint_id(id)
            viewer = _viewer(context)
            session = _session(context)
            saved = PostLifecycleService(
                session, _write_policy(context), _clock(context)
            ).update_post(viewer, post_id, input_value(input))
            view = PostProjection(
                session,
                author_lookup=_author_lookup(context),
                viewer_state_lookup=_viewer_state_lookup(context),
                block_lookup=_block_lookup(context),
            ).read([saved.id], saved.user_id, own_hidden=True)[saved.id]
            return to_federated_post(view)

        return mapped(execute)

    @strawberry.mutation
    def delete_post(self, info: Info[RequestContext, None], id: strawberry.ID) -> DeletePayload:
        def execute() -> DeletePayload:
            context = info.context
            _verify(context)
            post_id = _parse_bigint_id(id)
            return DeletePayload(
                success=PostLifecycleService(
                    _session(context), _write_policy(context), _clock(context)
                ).delete_post(_viewer(context), post_id)
            )

        return mapped(execute)


schema = strawberry.federation.Schema(
    query=ContentFederationQuery,
    mutation=ContentFederationMutation,
    types=[Post],
    enable_federation_2=True,
)


def export_sdl() -> str:
    """Return the Strawberry Federation SDL for the content subgraph."""
    return subgraph_sdl(schema)
