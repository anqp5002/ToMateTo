"""E2E S9: one `POST /graphql` on the real app serves every group's operations."""

from io import BytesIO
from pathlib import Path
from typing import Any

from db.testing import engine, session  # noqa: F401  (Alembic head: full app schema)
from PIL import Image
from pytest import MonkeyPatch
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from tomateto.main import app
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import InMemoryStreamTransport
from tomateto.services.discovery.consumers.handlers import register_consumers
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (64, 48), "green").save(buffer, format="PNG")
    return buffer.getvalue()


def _ok(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    return dict(body["data"])


def test_one_graphql_endpoint_serves_all_s9_groups(
    session: Session,  # noqa: F811
    identity_config: IdentityConfig,
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    owner_id = 1  # seeded by db.testing.session
    owner = AccountRepository(session).find_by_id(owner_id)
    assert owner is not None
    token = SessionTokenService(identity_config, Clock()).issue(owner).raw
    auth = {"Authorization": f"Bearer {token}"}
    connection = session.connection()

    with TestClient(app) as client:
        app.state.graphql_session_factory = lambda: Session(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )

        # Content REST: upload goes through the same app and port.
        upload = client.post(
            "/media/uploads",
            headers=auth,
            files={"file": ("dish.png", _png(), "image/png")},
            data={"purpose": "POST"},
        )
        assert upload.status_code == 201, upload.text
        upload_id = upload.json()["uploadId"]

        def gql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
            return _ok(
                client.post(
                    "/graphql", headers=auth, json={"query": query, "variables": variables or {}}
                )
            )

        # Content: createPost with the uploaded image, then post + feed.
        created = gql(
            "mutation($input:CreatePostInput!){createPost(input:$input)"
            "{id dishName author{id} images{url}}}",
            {
                "input": {
                    "dishName": "Bún chả tích hợp",
                    "images": [{"position": 0, "uploadId": upload_id}],
                }
            },
        )["createPost"]
        post_id = created["id"]
        assert created["author"]["id"] == str(owner_id)
        assert len(created["images"]) == 1
        assert gql("query($id:ID!){post(id:$id){id dishName}}", {"id": post_id})["post"]["id"] == (
            post_id
        )
        feed = gql("{feed(mode:LATEST){edges{node{id}} pageInfo{hasNextPage endCursor}}}")
        assert post_id in {edge["node"]["id"] for edge in feed["feed"]["edges"]}

        # Social: setLike + profile.
        like = gql(
            "mutation($id:ID!){setLike(postId:$id, liked:true){postId liked likeCount}}",
            {"id": post_id},
        )["setLike"]
        assert like == {"postId": post_id, "liked": True, "likeCount": 1}
        profile = gql("query($id:ID!){profile(userId:$id){id visibleFields}}", {"id": owner_id})
        assert profile["profile"]["id"] == str(owner_id)

        # Deliver outbox events (PostCreated, PostLiked) to Discovery's read model.
        transport = InMemoryStreamTransport()
        relay = OutboxRelay(app.state.graphql_session_factory, transport)
        discovery_runner = ConsumerRunner(
            consumer="discovery-relay",
            session_factory=app.state.graphql_session_factory,
            transport=transport,
        )
        register_consumers(discovery_runner)
        assert relay.run_once() == 2
        assert discovery_runner.run_once() == 2

        # Discovery (signed in, so the wired BlockFilter is used) + Assistant.
        search = gql(
            '{search(query:"bun cha tich hop", type:POST)'
            "{edges{node{type post{id author{id}}}} pageInfo{hasNextPage}}}"
        )
        found = [edge["node"]["post"]["id"] for edge in search["search"]["edges"]]
        assert post_id in found
        assert "state" in gql("{trending{state}}")["trending"]
        sessions = gql("{assistantSessions{edges{node{id}} pageInfo{hasNextPage}}}")
        assert sessions["assistantSessions"]["edges"] == []
