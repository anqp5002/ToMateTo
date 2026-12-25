"""Content GraphQL operations composed into the shared root schema."""

from collections.abc import Callable
from enum import StrEnum
from typing import Any, Protocol, TypeVar, cast

import strawberry
from pydantic import ValidationError as InputValidationError
from sqlalchemy.orm import Session
from strawberry.types import Info

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.common_types import (
    PageInfo,
    PageInput,
    Post,
    PostImage,
    PriceRange,
    PublicUser,
    Recipe,
    Restaurant,
)
from tomateto.service_kit.errors import ErrorMapper, FieldError
from tomateto.service_kit.errors import SharedAuthorizationError as AuthorizationError
from tomateto.service_kit.errors import SharedValidationError as ValidationError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import PageRequest, RepositoryPage
from tomateto.service_kit.principal import ContentPrincipal as Principal
from tomateto.services.content.business.contracts import (
    ContentWritePolicy,
    PostInput,
    TimeSource,
    WritePolicy,
    invalid,
)
from tomateto.services.content.business.feed_service import FeedQueryService
from tomateto.services.content.business.post_service import PostLifecycleService
from tomateto.services.content.contracts import (
    AuthorLookup,
    BlockLookup,
    TrendingLookup,
    ViewerStateLookup,
)
from tomateto.services.content.dataaccess.post_projection import PostProjection, PostView

T = TypeVar("T")


class _SessionScope(Protocol):
    session: Session


def mapped(action: Callable[[], T]) -> T:
    try:
        return action()
    except Exception as error:
        raise ErrorMapper().to_graphql_error(error) from None


@strawberry.enum
class FeedMode(StrEnum):
    LATEST = "LATEST"
    TRENDING = "TRENDING"


@strawberry.input
class PostImageInput:
    position: int
    image_id: strawberry.ID | None = None
    upload_id: strawberry.ID | None = None


@strawberry.input
class RecipeInput:
    ingredients: list[str] | None = None
    instructions: list[str] | None = None


@strawberry.input(name="CreatePostInput")
class CreateInput:
    dish_name: str
    caption: str | None = None
    images: list[PostImageInput] | None = None
    restaurant_id: strawberry.ID | None = None
    restaurant_name: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    price_range: PriceRange | None = None
    feeling: str | None = None
    recipe: RecipeInput | None = None


@strawberry.input(name="UpdatePostInput")
class UpdateInput:
    dish_name: str | None = None
    caption: str | None = None
    images: list[PostImageInput] | None = None
    restaurant_id: strawberry.ID | None = None
    restaurant_name: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    price_range: PriceRange | None = None
    feeling: str | None = None
    recipe: RecipeInput | None = None


@strawberry.type
class DeletePayload:
    success: bool


def _session(context: RequestContext) -> Session:
    return cast(_SessionScope, context.scope).session


def _state(context: RequestContext) -> Any:
    request = context.request
    return request.app.state if request is not None else None


def _write_policy(context: RequestContext) -> WritePolicy:
    state = _state(context)
    return cast(WritePolicy, getattr(state, "content_write_policy", None) or ContentWritePolicy())


def _clock(context: RequestContext) -> TimeSource:
    state = _state(context)
    return cast(TimeSource, getattr(state, "content_clock", None) or Clock())


def _viewer(context: RequestContext) -> Principal | None:
    """Adapt `service_kit.principal.Principal` to `ContentPrincipal`."""
    viewer = context.principal
    if viewer is None:
        return None
    return Principal(viewer.user_id, str(viewer.jti), viewer.version)


def _verify(context: RequestContext) -> None:
    """Raise the deferred token error when the root schema did not short-circuit."""
    error = getattr(context, "auth_error", None)
    if error is not None:
        raise AuthorizationError(getattr(error, "code", "UNAUTHENTICATED"))


def _resolve_adapter(
    context: RequestContext,
    factory_attr: str,
    instance_attr: str,
) -> Any:
    state = _state(context)
    if state is None:
        return None
    instance = getattr(state, instance_attr, None)
    if instance is not None:
        return instance
    factory = getattr(state, factory_attr, None)
    if callable(factory):
        return factory(context)
    return None


def _author_lookup(context: RequestContext) -> AuthorLookup | None:
    return cast(
        AuthorLookup | None,
        _resolve_adapter(context, "author_lookup_for", "author_lookup"),
    )


def _viewer_state_lookup(context: RequestContext) -> ViewerStateLookup | None:
    return cast(
        ViewerStateLookup | None,
        _resolve_adapter(context, "viewer_state_lookup_for", "viewer_state_lookup"),
    )


def _block_lookup(context: RequestContext) -> BlockLookup | None:
    lookup = _resolve_adapter(context, "block_lookup_for", "block_lookup")
    if lookup is not None:
        return cast(BlockLookup, lookup)
    state = _state(context)
    legacy_factory = getattr(state, "block_filter_for", None) if state is not None else None
    if callable(legacy_factory):
        return cast(BlockLookup, legacy_factory(context))
    return None


def _trending_lookup(context: RequestContext) -> TrendingLookup | None:
    return cast(
        TrendingLookup | None,
        _resolve_adapter(context, "trending_lookup_for", "trending_lookup"),
    )


def _excluded_user_ids(context: RequestContext) -> frozenset[int]:
    """Resolve two-way blocked user IDs for the current viewer."""
    if context.principal is None:
        return frozenset()
    lookup = _block_lookup(context)
    if lookup is None:
        return frozenset()
    return lookup.for_viewer(context.principal.user_id)


def _feed_service(context: RequestContext) -> FeedQueryService:
    return FeedQueryService(
        _session(context),
        author_lookup=_author_lookup(context),
        viewer_state_lookup=_viewer_state_lookup(context),
        block_lookup=_block_lookup(context),
        trending_lookup=_trending_lookup(context),
    )


def post_type(view: PostView) -> Post:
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
            PostImage(id=strawberry.ID(str(i.id)), url=i.url, position=i.position)
            for i in view.images
        ],
        author=PublicUser(
            id=strawberry.ID(str(view.user_id)),
            display_name=view.author_name,
            avatar_url=view.avatar_url,
        ),
        price_range=PriceRange(view.price_range) if view.price_range else None,
        address=view.address,
        restaurant=restaurant,
        recipe=Recipe(ingredients=view.ingredients, instructions=view.instructions),
        feeling=view.feeling,
        latitude=view.latitude,
        longitude=view.longitude,
        like_count=view.like_count,
        is_liked_by_viewer=view.is_liked,
        is_saved_by_viewer=view.is_saved,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


@strawberry.type
class PostEdge:
    cursor: str
    node: Post


@strawberry.type
class PostConnection:
    edges: list[PostEdge]
    page_info: PageInfo


def connection(page: RepositoryPage[PostView]) -> PostConnection:
    return PostConnection(
        edges=[PostEdge(cursor=edge.cursor, node=post_type(edge.node)) for edge in page.edges],
        page_info=PageInfo(end_cursor=page.next_cursor, has_next_page=page.has_next),
    )


def request_page(page: PageInput | None) -> PageRequest:
    return PageRequest.of(page.first, page.after) if page else PageRequest()


_MAX_BIGINT = 9_223_372_036_854_775_807


def _camel_case(segment: str | int) -> str:
    if isinstance(segment, int):
        return str(segment)
    parts = segment.split("_")
    return parts[0] + "".join(part[:1].upper() + part[1:] for part in parts[1:] if part)


def _parse_bigint_id(raw_id: strawberry.ID, field: str = "id") -> int:
    try:
        parsed = int(raw_id)
    except ValueError:
        raise invalid(field) from None
    if not (1 <= parsed <= _MAX_BIGINT):
        raise invalid(field)
    return parsed


def input_value(value: CreateInput | UpdateInput) -> PostInput:
    try:
        return PostInput.model_validate(strawberry.asdict(value))
    except InputValidationError as exc:
        field_errors = [
            FieldError(
                field=".".join(_camel_case(part) for part in err["loc"]) or "input",
                code="INVALID_VALUE",
                message="Invalid input",
            )
            for err in exc.errors()
        ]
        raise ValidationError(field_errors=field_errors) from None


@strawberry.type
class ContentQuery:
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
            return connection(result)

        return mapped(execute)

    @strawberry.field
    def my_posts(
        self, info: Info[RequestContext, None], page: PageInput | None = None
    ) -> PostConnection:
        def execute() -> PostConnection:
            context = info.context
            _verify(context)
            return connection(_feed_service(context).my_posts(request_page(page), _viewer(context)))

        return mapped(execute)

    @strawberry.field
    def post(self, info: Info[RequestContext, None], id: strawberry.ID) -> Post | None:
        def execute() -> Post | None:
            context = info.context
            _verify(context)
            post_id = _parse_bigint_id(id)
            return post_type(
                _feed_service(context).get_post(
                    post_id,
                    _viewer(context),
                    excluded_user_ids=_excluded_user_ids(context),
                )
            )

        return mapped(execute)


def create_post_view(context: RequestContext, value: CreateInput) -> PostView:
    """Return the new owner's post without a post-commit dependency on Social (#86)."""
    _verify(context)
    viewer = _viewer(context)
    saved = PostLifecycleService(
        _session(context), _write_policy(context), _clock(context)
    ).create_post(viewer, input_value(value))
    return _feed_service(context).get_post(saved.id, viewer, excluded_user_ids=())


@strawberry.type
class ContentMutation:
    @strawberry.mutation
    def create_post(self, info: Info[RequestContext, None], input: CreateInput) -> Post:
        return mapped(lambda: post_type(create_post_view(info.context, input)))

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
            return post_type(view)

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


Query = ContentQuery
Mutation = ContentMutation
