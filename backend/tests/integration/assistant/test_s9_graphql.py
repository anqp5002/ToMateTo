"""Exercise assistant GraphQL operations with real repositories and PostgreSQL."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.requests import Request

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.services.discovery.business.assistant_service import AssistantService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion
from tomateto.services.discovery.presentation.graphql.assistant import (
    AssistantMutation,
    AssistantQuery,
)


class _DummyVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("not used")


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_assistant_graphql_uses_real_repository_and_maps_auth_error(
    session: Session, clock: FixedClock
) -> None:
    owner = 1
    post = 201
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(101, "Món S9", updated_at=now)
    rm.upsert_search_document(
        post_id=post,
        author_id=owner,
        dish_id=101,
        dish_name="Món S9",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )
    app = FastAPI()
    app.state.assistant_service_factory = lambda context: AssistantService(
        session,
        clock,
        AiAdapterFake(AiCompletion("Gợi ý", post_ids=(post,))),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(session),
        excluded_user_ids=frozenset(),
    )
    context = RequestContext(Principal(owner, uuid4(), 0), Scope(_DummyVerifier()), clock)
    context.request = Request({"type": "http", "headers": [], "app": app})
    schema = strawberry.Schema(query=AssistantQuery, mutation=AssistantMutation)
    mutation = """mutation { askAssistant(input: {message: "Gợi ý món"}) {
        sessionId message { id status content }
    } }"""
    response = schema.execute_sync(mutation, context_value=context)
    assert response.errors is None
    assert response.data is not None
    assert response.data["askAssistant"]["message"]["status"] == "OK"
    sessions = schema.execute_sync(
        "{ assistantSessions { edges { node { id } } } }", context_value=context
    )
    assert sessions.errors is None and sessions.data is not None
    assert len(sessions.data["assistantSessions"]["edges"]) == 1
    context.principal = None
    denied = schema.execute_sync(mutation, context_value=context)
    assert denied.errors and denied.errors[0].extensions == {"code": "UNAUTHENTICATED"}


def test_s10_assistant_draft_uses_local_names_and_checks_owner(
    session: Session, clock: FixedClock
) -> None:
    rm = ReadModelRepository(session)
    rm.upsert_dish(1, "Phở bò", updated_at=clock.now())
    rm.upsert_restaurant(4, "Quán A", None, None, None, updated_at=clock.now())
    provider = AiAdapterFake(
        AiCompletion(
            "Bài viết không tồn tại",
            dish_ids=(1, 2**80),
            restaurant_ids=(4, 888),
            post_ids=(12345,),
            draft={
                "dishName": "pho bo",
                "restaurantName": "quan a",
                "caption": "Thử user@example.org",
                "recipe": {"ingredients": [" Bò "], "instructions": [" Nấu "]},
                "other": "ignore",
            },
        )
    )
    service = AssistantService(
        session,
        clock,
        provider,
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(session),
        excluded_user_ids=frozenset(),
    )
    owner = Principal(1, uuid4(), 0)
    reply = service.ask("Món ngon", None, owner).message
    assert reply.status == "OK"
    assert reply.content == "Bạn có thể tham khảo món Phở bò. Quán gợi ý: Quán A."
    app = FastAPI()
    app.state.assistant_service_factory = lambda ctx: service
    context = RequestContext(owner, Scope(_DummyVerifier()), clock)
    context.request = Request({"type": "http", "headers": [], "app": app})
    schema = strawberry.Schema(query=AssistantQuery, mutation=AssistantMutation)
    operation = """mutation Draft($id: ID!) {
        useAssistantDraft(messageId: $id) {
            dishName caption restaurantName recipe {ingredients instructions}
        }
    }"""
    variables = {"id": str(reply.id)}
    result = schema.execute_sync(operation, context_value=context, variable_values=variables)
    assert result.errors is None
    assert result.data == {
        "useAssistantDraft": {
            "dishName": "Phở bò",
            "restaurantName": "Quán A",
            "caption": "Thử [đã ẩn]",
            "recipe": {"ingredients": ["Bò"], "instructions": ["Nấu"]},
        }
    }
    assert session.scalar(text("SELECT count(*) FROM posts")) == 0
    assert len(provider.calls) == 1
    for viewer, code in ((Principal(2, uuid4(), 0), "FORBIDDEN"), (None, "UNAUTHENTICATED")):
        context.principal = viewer
        denied = schema.execute_sync(operation, context_value=context, variable_values=variables)
        assert denied.data is None and denied.errors
        assert denied.errors[0].extensions and denied.errors[0].extensions["code"] == code
    context.principal = owner
    rm.upsert_restaurant(5, "Quán A", "Another location", None, None, updated_at=clock.now())
    missing = schema.execute_sync(operation, context_value=context, variable_values=variables)
    assert missing.data is None and missing.errors
    assert missing.errors[0].extensions
    assert missing.errors[0].extensions["code"] == "NOT_FOUND"
