"""Exercise assistant GraphQL operations with real repositories and PostgreSQL."""

from dataclasses import dataclass
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy.orm import Session
from starlette.requests import Request
from tests.support.factories import insert_post, insert_user

from tomateto.bootstrap.identity_scope import build_identity_service
from tomateto.business.identity.config import IdentityConfig
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext, SessionVerifier
from tomateto.service_kit.clock import FixedClock
from tomateto.services.discovery.business.assistant.assistant_service import AssistantService
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_assistant_graphql_uses_real_repository_and_maps_auth_error(
    db_session: Session, identity_config: IdentityConfig, clock: FixedClock
) -> None:
    owner = insert_user(db_session.connection())
    post = insert_post(db_session.connection(), user_id=owner)
    app = FastAPI()
    app.state.assistant_service_factory = lambda context: AssistantService(
        db_session,
        clock,
        AiAdapterFake(AiCompletion("Gợi ý", post_ids=(post,))),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(db_session),
        excluded_user_ids=frozenset(),
    )
    scope = Scope(build_identity_service(db_session, identity_config, clock))
    context = RequestContext(Principal(owner, uuid4(), 0), scope, clock)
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
