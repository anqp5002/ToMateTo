"""E2E like flow: `POST /graphql` `setLike` -> `outbox` -> Redis Streams -> Notification."""

from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from db.testing import engine, session  # noqa: F401
from PIL import Image
from pytest import MonkeyPatch
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from tests.conftest import ensure_database, resolve_test_database_url
from tomateto.main import app
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.events import Event
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import DEFAULT_REDIS_URL, RedisStreamTransport, stream_name_for
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.notification.consumers.post_liked import (
    handle_post_liked,
    register_notification_consumers,
)

pytestmark = pytest.mark.redis


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (64, 48), "green").save(buffer, format="PNG")
    return buffer.getvalue()


def _gql_ok(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    return dict(body["data"])


def _redis_or_skip() -> redis.Redis:
    url = os.environ.get("REDIS_URL") or DEFAULT_REDIS_URL
    client = redis.Redis.from_url(url, decode_responses=True)
    try:
        client.ping()
    except redis.RedisError as exc:
        pytest.skip(f"Redis unavailable at {url}: {exc}")
    return client


@pytest.fixture(scope="session")
def e2e_base_db_ready() -> None:
    ensure_database(resolve_test_database_url())


def test_like_flow_graphql_outbox_redis_notification_idempotent(
    e2e_base_db_ready: None,
    session: Session,  # noqa: F811
    identity_config: IdentityConfig,
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    del e2e_base_db_ready
    redis_client = _redis_or_skip()
    prefix = f"tomateto:e2e:{uuid4().hex}:events:"
    transport = RedisStreamTransport(client=redis_client, stream_prefix=prefix)

    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    # Keep the block lists cached for these test accounts inside this test.
    monkeypatch.setattr(app.state, "social_block_cache", None, raising=False)

    author_id = 1
    liker_id = 2
    accounts = AccountRepository(session)
    author = accounts.find_by_id(author_id)
    liker = accounts.find_by_id(liker_id)
    assert author is not None
    assert liker is not None

    token_service = SessionTokenService(identity_config, Clock())
    author_headers = {"Authorization": f"Bearer {token_service.issue(author).raw}"}
    liker_headers = {"Authorization": f"Bearer {token_service.issue(liker).raw}"}
    connection = session.connection()

    try:
        with TestClient(app) as client:
            app.state.graphql_session_factory = lambda: Session(
                bind=connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )

            # User A (author_id=1) creates a post via REST upload + GraphQL createPost.
            upload = client.post(
                "/media/uploads",
                headers=author_headers,
                files={"file": ("pho.png", _png(), "image/png")},
                data={"purpose": "POST"},
            )
            assert upload.status_code == 201, upload.text
            upload_id = upload.json()["uploadId"]

            created = _gql_ok(
                client.post(
                    "/graphql",
                    headers=author_headers,
                    json={
                        "query": "mutation($input:CreatePostInput!){createPost(input:$input){id}}",
                        "variables": {
                            "input": {
                                "dishName": "Phở bò",
                                "images": [{"position": 0, "uploadId": upload_id}],
                            }
                        },
                    },
                )
            )["createPost"]
            post_id = int(created["id"])

            # Flush initial PostCreated outbox row so the relay step measures setLike 1 -> 0.
            relay = OutboxRelay(app.state.graphql_session_factory, transport)
            assert relay.run_once() == 1

            # 1. User B (liker_id=2) calls GraphQL mutation setLike(postId, liked: true).
            like_result = _gql_ok(
                client.post(
                    "/graphql",
                    headers=liker_headers,
                    json={
                        "query": (
                            "mutation($id:ID!){setLike(postId:$id, liked:true)"
                            "{postId liked likeCount}}"
                        ),
                        "variables": {"id": str(post_id)},
                    },
                )
            )["setLike"]
            assert like_result == {"postId": str(post_id), "liked": True, "likeCount": 1}

            # 2. Social did NOT write directly to notifications, and wrote 1 PostLiked outbox row.
            noti_before = session.execute(
                text("SELECT COUNT(*) FROM notifications WHERE user_id = :author"),
                {"author": author_id},
            ).scalar_one()
            assert noti_before == 0

            outbox_rows = (
                session.execute(
                    text(
                        "SELECT id, type, version, producer, occurred_at, data "
                        "FROM outbox WHERE published_at IS NULL"
                    )
                )
                .mappings()
                .all()
            )
            assert len(outbox_rows) == 1
            outbox_row = outbox_rows[0]
            assert outbox_row["type"] == "PostLiked"
            assert outbox_row["data"] == {
                "postId": str(post_id),
                "likerId": str(liker_id),
                "authorId": str(author_id),
                "liked": True,
            }

            # 3. Relay pushes PostLiked to RedisStreamTransport (1 first run, 0 second run).
            assert relay.run_once() == 1
            assert relay.run_once() == 0

            # 4. ConsumerRunner + Notification consumer creates exactly 1 notification (idempotent).
            noti_runner = ConsumerRunner(
                consumer="notification-e2e",
                session_factory=app.state.graphql_session_factory,
                transport=transport,
            )
            register_notification_consumers(noti_runner)
            assert noti_runner.run_once() == 1

            notifications = (
                session.execute(
                    text(
                        "SELECT user_id, actor_id, post_id, type "
                        "FROM notifications WHERE user_id = :author"
                    ),
                    {"author": author_id},
                )
                .mappings()
                .all()
            )
            assert len(notifications) == 1
            assert dict(notifications[0]) == {
                "user_id": author_id,
                "actor_id": liker_id,
                "post_id": post_id,
                "type": "LIKE",
            }

            # Re-delivering the same event via Redis or handler stays idempotent (1 row).
            duplicate_event = Event(
                id=UUID(str(outbox_row["id"])),
                type="PostLiked",
                version=int(outbox_row["version"]),
                occurred_at=outbox_row["occurred_at"],
                producer=str(outbox_row["producer"]),
                data=dict(outbox_row["data"]),
            )
            transport.publish(duplicate_event)
            assert noti_runner.run_once() == 0
            assert handle_post_liked(session, duplicate_event) is False

            noti_after = session.execute(
                text("SELECT COUNT(*) FROM notifications WHERE user_id = :author"),
                {"author": author_id},
            ).scalar_one()
            assert noti_after == 1
    finally:
        redis_client.delete(
            stream_name_for("PostCreated", prefix),
            stream_name_for("PostLiked", prefix),
        )
        transport.close()
