"""GraphQL operations for assistant conversations."""

from collections.abc import Callable
from datetime import datetime
from typing import TypeVar, cast

import strawberry
from strawberry.types import Info

from tomateto.service_kit.errors import ErrorMapper, ValidationError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.business.assistant_service import (
    AssistantReplyData,
    AssistantService,
)
from tomateto.services.discovery.business.post_draft import PostDraftData
from tomateto.services.discovery.domain.chat import ChatMessage
from tomateto.services.discovery.presentation.discovery_common import (
    Cursor,
    PageInfo,
    PageInput,
    Recipe,
)


@strawberry.input
class LocationInput:
    latitude: float
    longitude: float


@strawberry.input
class AskAssistantInput:
    message: str
    session_id: strawberry.ID | None = None
    location: LocationInput | None = None


@strawberry.input
class AssistantRetryInput:
    message_id: strawberry.ID


@strawberry.type
class AssistantDraft:
    dish_name: str | None
    caption: str | None
    recipe: Recipe | None
    restaurant_name: str | None


@strawberry.type
class AssistantMessage:
    id: strawberry.ID
    role: str
    content: str
    status: str
    created_at: datetime
    draft: AssistantDraft | None


@strawberry.type
class AssistantSession:
    id: strawberry.ID
    created_at: datetime
    last_message_at: datetime | None


@strawberry.type
class AssistantMessageEdge:
    cursor: Cursor
    node: AssistantMessage


@strawberry.type
class AssistantSessionEdge:
    cursor: Cursor
    node: AssistantSession


@strawberry.type
class AssistantMessageConnection:
    edges: list[AssistantMessageEdge]
    page_info: PageInfo


@strawberry.type
class AssistantSessionConnection:
    edges: list[AssistantSessionEdge]
    page_info: PageInfo


@strawberry.type
class AssistantReply:
    session_id: strawberry.ID
    message: AssistantMessage


T = TypeVar("T")


def _mapped(action: Callable[[], T]) -> T:
    try:
        return action()
    except Exception as error:
        raise ErrorMapper().to_graphql_error(error) from None


def _id(value: strawberry.ID) -> int:
    try:
        parsed = int(value)
        if not 0 < parsed < 2**63:
            raise ValueError
        return parsed
    except (ValueError, TypeError):
        raise ValidationError("Mã không hợp lệ.") from None


def _service(
    info: Info[RequestContext, None], *, owner_data_only: bool = False
) -> AssistantService:
    request = info.context.request
    if request is None:
        raise RuntimeError("Missing request context.")
    state = request.app.state
    factory = cast("ServiceFactory", state.assistant_service_factory)
    if owner_data_only:
        factory = cast("ServiceFactory", getattr(state, "assistant_owner_service_factory", factory))
    return factory(info.context)


ServiceFactory = Callable[[RequestContext], AssistantService]


def _page(page: PageInput | None) -> PageRequest:
    return (
        PageRequest.from_input(
            page.first, str(page.after) if page and page.after is not None else None
        )
        if page
        else PageRequest()
    )


def _draft(data: PostDraftData) -> AssistantDraft:
    recipe = (
        Recipe(
            ingredients=list(data.ingredients) if data.ingredients is not None else None,
            instructions=list(data.instructions) if data.instructions is not None else None,
        )
        if data.ingredients is not None or data.instructions is not None
        else None
    )
    return AssistantDraft(
        dish_name=data.dish_name,
        caption=data.caption,
        recipe=recipe,
        restaurant_name=data.restaurant_name,
    )


def _message(row: ChatMessage) -> AssistantMessage:
    draft = PostDraftData.from_payload(row.post_draft)
    return AssistantMessage(
        id=strawberry.ID(str(row.id)),
        role=row.role,
        content=row.content,
        status=row.status,
        created_at=row.created_at,
        draft=_draft(draft) if draft is not None else None,
    )


def _reply(value: AssistantReplyData) -> AssistantReply:
    return AssistantReply(
        session_id=strawberry.ID(str(value.session_id)), message=_message(value.message)
    )


@strawberry.type
class AssistantQuery:
    @strawberry.field
    def assistant_sessions(
        self, info: Info[RequestContext, None], page: PageInput | None = None
    ) -> AssistantSessionConnection:
        result = _mapped(
            lambda: _service(info, owner_data_only=True).list_sessions(
                info.context.principal, _page(page)
            )
        )
        return AssistantSessionConnection(
            edges=[
                AssistantSessionEdge(
                    cursor=Cursor(e.cursor),
                    node=AssistantSession(
                        id=strawberry.ID(str(e.node.id)),
                        created_at=e.node.created_at,
                        last_message_at=e.node.last_message_at,
                    ),
                )
                for e in result.edges
            ],
            page_info=PageInfo(
                end_cursor=Cursor(result.next_cursor) if result.next_cursor else None,
                has_next_page=result.has_next,
            ),
        )

    @strawberry.field
    def assistant_history(
        self,
        info: Info[RequestContext, None],
        session_id: strawberry.ID | None = None,
        page: PageInput | None = None,
    ) -> AssistantMessageConnection:
        result = _mapped(
            lambda: _service(info, owner_data_only=True).history(
                _id(session_id) if session_id else None, info.context.principal, _page(page)
            )
        )
        return AssistantMessageConnection(
            edges=[
                AssistantMessageEdge(cursor=Cursor(e.cursor), node=_message(e.node))
                for e in result.edges
            ],
            page_info=PageInfo(
                end_cursor=Cursor(result.next_cursor) if result.next_cursor else None,
                has_next_page=result.has_next,
            ),
        )


@strawberry.type
class AssistantMutation:
    @strawberry.mutation
    def ask_assistant(
        self, info: Info[RequestContext, None], input: AskAssistantInput
    ) -> AssistantReply:
        if input.location is not None and not (
            -90 <= input.location.latitude <= 90 and -180 <= input.location.longitude <= 180
        ):
            raise ErrorMapper().to_graphql_error(ValidationError("Vị trí không hợp lệ."))
        result = _mapped(
            lambda: _service(info).ask(
                input.message,
                _id(input.session_id) if input.session_id else None,
                info.context.principal,
                (input.location.latitude, input.location.longitude) if input.location else None,
            )
        )
        return _reply(result)

    @strawberry.mutation
    def retry_assistant(
        self, info: Info[RequestContext, None], input: AssistantRetryInput
    ) -> AssistantReply:
        return _reply(
            _mapped(lambda: _service(info).retry(_id(input.message_id), info.context.principal))
        )

    @strawberry.mutation
    def use_assistant_draft(
        self, info: Info[RequestContext, None], message_id: strawberry.ID
    ) -> AssistantDraft:
        return _draft(
            _mapped(
                lambda: _service(info, owner_data_only=True).create_post_draft(
                    _id(message_id), info.context.principal
                )
            )
        )
