"""Tests for `tomateto.service_kit.testing` (`InMemoryBus`, `FakeInternalClient`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import IntegrationError, ValidationError
from tomateto.service_kit.events import Event
from tomateto.service_kit.graphql_context import RequestContext, RequestScope, SessionVerifier
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.testing import (
    TEST_KEY,
    FakeInternalClient,
    InMemoryBus,
    sign_for_test,
)


class _DummyVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("not called")


class _DummyScope:
    session_verifier: SessionVerifier = _DummyVerifier()


class _FakeSession:
    pass


def _make_ctx(user_id: int = 30) -> RequestContext:
    return RequestContext(
        Principal(user_id=user_id, jti=uuid4(), version=0),
        cast(RequestScope, _DummyScope()),
        Clock(),
        request_id="test-req-1",
    )


def test_in_memory_bus_subscribe_and_deliver() -> None:
    bus = InMemoryBus()
    received: list[str] = []

    bus.subscribe({"PostLiked"}, lambda _s, ev: received.append(f"h1:{ev.data['postId']}"))
    bus.subscribe(
        {"PostLiked", "PostSaved"},
        lambda _s, ev: received.append(f"h2:{ev.type}"),
    )

    event = Event.from_dict(
        {
            "id": str(uuid4()),
            "type": "PostLiked",
            "version": 1,
            "occurredAt": "2026-12-10T08:00:00Z",
            "producer": "social",
            "data": {"postId": "501"},
        }
    )
    bus.deliver(cast(Session, _FakeSession()), event)
    assert received == ["h1:501", "h2:PostLiked"]


def test_in_memory_bus_load_sample_reads_contract_json(tmp_path: Path) -> None:
    events_dir = tmp_path / "events"
    events_dir.mkdir(parents=True)
    sample_id = str(uuid4())
    (events_dir / "PostLiked.v1.json").write_text(
        json.dumps(
            {
                "id": sample_id,
                "type": "PostLiked",
                "version": 1,
                "occurredAt": "2026-12-10T08:00:00Z",
                "producer": "social",
                "data": {"postId": "501", "likerId": "30", "authorId": "12", "liked": True},
            }
        ),
        encoding="utf-8",
    )

    loaded = InMemoryBus.load_sample("PostLiked", contracts_dir=tmp_path)
    assert str(loaded.id) == sample_id
    assert loaded.type == "PostLiked"
    assert loaded.producer == "social"
    assert loaded.data["postId"] == "501"


def test_fake_internal_client_reads_contract_samples_and_supports_overrides(tmp_path: Path) -> None:
    internal_dir = tmp_path / "internal"
    internal_dir.mkdir(parents=True)
    (internal_dir / "get_internal_blocks_{userId}.json").write_text(
        json.dumps({"excludedUserIds": ["30", "41"]}),
        encoding="utf-8",
    )
    (internal_dir / "get_internal_posts_{id}_visible.json").write_text(
        json.dumps({"visible": True, "authorId": "12"}),
        encoding="utf-8",
    )
    (internal_dir / "post_internal_media_consume.json").write_text(
        json.dumps({"mediaId": "m1", "url": "/media/m1"}),
        encoding="utf-8",
    )

    client = FakeInternalClient(contracts_dir=tmp_path)
    ctx = _make_ctx(user_id=30)

    assert client.get("/internal/blocks/30", ctx=ctx) == {"excludedUserIds": ["30", "41"]}
    assert client.get("/internal/posts/501/visible?viewer=30", ctx=ctx) == {
        "visible": True,
        "authorId": "12",
    }
    assert client.post(
        "/internal/media/consume",
        {"uploadId": "u1", "ownerId": "12", "purpose": "AVATAR"},
        ctx=ctx,
    ) == {"mediaId": "m1", "url": "/media/m1"}

    assert len(client.calls) == 3
    assert client.calls[0].method == "GET"
    assert client.calls[0].user_id == 30

    client.set_response("GET", "/internal/blocks/30", {"excludedUserIds": []})
    assert client.get("/internal/blocks/30", ctx=ctx) == {"excludedUserIds": []}

    client.set_response("GET", "/internal/trending/posts", IntegrationError("down"))
    with pytest.raises(IntegrationError):
        client.get("/internal/trending/posts?first=10", ctx=ctx)

    client.set_response(
        "POST",
        "/internal/media/consume",
        {"code": "VALIDATION_FAILED", "detailCode": "IMAGE_PURPOSE"},
        status_code=422,
    )
    with pytest.raises(ValidationError) as caught:
        client.post("/internal/media/consume", {}, ctx=ctx)
    assert caught.value.field_errors[0].code == "IMAGE_PURPOSE"


def test_testing_reexports_test_key_and_sign_for_test() -> None:
    assert isinstance(TEST_KEY, bytes)
    assert sign_for_test(5)


@pytest.mark.parametrize(
    "event_type",
    [
        "UserRegistered",
        "UserProfileUpdated",
        "UserDeactivated",
        "PostCreated",
        "PostUpdated",
        "PostDeleted",
        "PostLiked",
        "PostSaved",
        "UserFollowed",
        "UserBlocked",
    ],
)
def test_in_memory_bus_loads_all_repo_event_samples(event_type: str) -> None:
    event = InMemoryBus.load_sample(event_type)
    assert event.type == event_type
    assert event.version == 1
    assert event.producer
    assert isinstance(event.data, dict)


def test_fake_internal_client_loads_all_repo_internal_samples() -> None:
    client = FakeInternalClient()
    ctx = _make_ctx(user_id=12)

    auth = client.post("/internal/auth/verify", {"token": "jwt"}, ctx=ctx)
    blocks = client.get("/internal/blocks/12", ctx=ctx)
    visible = client.get("/internal/posts/501/visible?viewer=30", ctx=ctx)
    consumed = client.post(
        "/internal/media/consume",
        {"uploadId": "u1", "ownerId": "12", "purpose": "AVATAR"},
        ctx=ctx,
    )
    trending = client.get("/internal/trending/posts?first=10", ctx=ctx)

    assert "userId" in auth
    assert "excludedUserIds" in blocks
    assert "visible" in visible
    assert "mediaId" in consumed
    assert "items" in trending
