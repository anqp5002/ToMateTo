"""HTTP GraphQL integration through the real application and shared identity context."""

from datetime import UTC, datetime
from typing import cast

from pytest import MonkeyPatch
from sqlalchemy.orm import Session, sessionmaker
from starlette.testclient import TestClient

from tomateto.bootstrap.graphql_runtime import GraphQLScope
from tomateto.main import app
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.social.dataaccess.block_repository import BlockRepository


def test_graphql_http_search_trending_and_assistant_auth(
    session: Session,
    identity_config: IdentityConfig,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    owner = 1
    user = AccountRepository(session).find_by_id(owner)
    assert user is not None
    token = SessionTokenService(identity_config, Clock()).issue(user).raw
    dish = 701
    ReadModelRepository(session).upsert_dish(dish, "Phở HTTP S9", updated_at=datetime.now(tz=UTC))
    connection = session.connection()
    session_factory = sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    with TestClient(app) as client:
        app.state.graphql_session_factory = session_factory
        query = {
            "query": '{ search(query: "pho http s9", type: DISH) '
            "{ edges { node { dish { id name } } } } }"
        }
        wired = client.post("/graphql", headers={"Authorization": f"Bearer {token}"}, json=query)
        assert "errors" not in wired.json()
        assert wired.json()["data"]["search"]["edges"][0]["node"]["dish"]["id"] == str(dish)
        wired_trending = client.post(
            "/graphql",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": "{ trending { state } }"},
        )
        assert "errors" not in wired_trending.json()
        guest_trending = client.post("/graphql", json={"query": "{ trending { state } }"})
        assert guest_trending.json()["data"]["trending"]["state"] == "WAITING"

        class TestBlockFilter:
            def __init__(self, context: RequestContext) -> None:
                self._repository = BlockRepository(cast(GraphQLScope, context.scope).session)

            def for_viewer(self, viewer_id: int) -> frozenset[int]:
                return frozenset(self._repository.list_blocked_user_ids(viewer_id))

        monkeypatch.setattr(app.state, "block_filter_for", TestBlockFilter, raising=False)
        response = client.post(
            "/graphql",
            headers={"Authorization": f"Bearer {token}"},
            json=query,
        )
        assert response.status_code == 200
        body = response.json()
        assert "errors" not in body
        assert body["data"]["search"]["edges"][0]["node"]["dish"]["id"] == str(dish)
        invalid = client.post(
            "/graphql", json={"query": '{ search(query: "x") { edges { cursor } } }'}
        )
        assert invalid.status_code == 200
        assert invalid.json()["errors"][0]["extensions"]["code"] == "VALIDATION_FAILED"
        trending = client.post(
            "/graphql", json={"query": "{ trending { state edges { cursor } } }"}
        )
        assert trending.status_code == 200
        assert trending.json()["data"]["trending"]["state"] == "WAITING"
        denied = client.post(
            "/graphql",
            json={
                "query": 'mutation { askAssistant(input: {message: "Gợi ý món"}) { sessionId } }'
            },
        )
        assert denied.status_code == 200
        assert denied.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
