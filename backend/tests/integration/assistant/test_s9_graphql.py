"""Exercise assistant GraphQL operations with real repositories and PostgreSQL."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import strawberry
from fastapi import FastAPI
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
