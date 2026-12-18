"""Sprint A Content microservice tests: outbox, consumer, internal API, trending fallback."""

from __future__ import annotations

import json
import time
from collections.abc import Collection
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import (
    outbox,
    post_tags,
    processed_events,
    profile_media_grants,
    tags,
)
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.errors import IntegrationError
from tomateto.service_kit.events import Event
from tomateto.service_kit.graphql_context import RequestContext, RequestScope, SessionVerifier
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.pagination import PageRequest
from tomateto.service_kit.principal import TEST_KEY, Principal, sign_for_test
from tomateto.service_kit.principal import ContentPrincipal as ContentPrincipal
from tomateto.service_kit.testing import InMemoryBus
from tomateto.services.content.business.contracts import ContentWritePolicy, ImageInput, PostInput
from tomateto.services.content.business.feed_service import FeedQueryService
from tomateto.services.content.business.media_service import MediaService
from tomateto.services.content.business.post_service import PostLifecycleService
from tomateto.services.content.consumers import CONSUMER_NAME, register_consumers
from tomateto.services.content.contracts import TrendingItem, TrendingPage
from tomateto.services.content.dataaccess.media_upload_repo import MediaUploadRepository
from tomateto.services.content.domain.records import MediaAssetRecord
from tomateto.services.content.integration.internal_clients import InternalTrendingLookup
from tomateto.services.content.integration.media_storage import LocalMediaStorage
from tomateto.services.content.internal_api import router as content_internal_router

CONTRACTS_DIR = Path(__file__).resolve().parents[4] / "contracts"


def _load_schema(event_type: str) -> dict[str, object]:
    return cast(
        dict[str, object],
        json.loads(
            (CONTRACTS_DIR / "events" / "schema" / f"{event_type}.v1.schema.json").read_text(
                encoding="utf-8"
            )
        ),
    )


def _envelope_from_outbox_row(row: dict[str, object]) -> dict[str, object]:
    occurred = row["occurred_at"]
    assert isinstance(occurred, datetime)
    return {
        "id": str(row["id"]),
        "type": str(row["type"]),
        "version": int(str(row["version"])),
        "occurredAt": occurred.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "producer": str(row["producer"]),
        "data": row["data"],
    }


def _make_internal_client(
    session: Session,
    *,
    block_lookup: object | None = None,
) -> TestClient:
    connection = session.connection()
    app = FastAPI()
    app.include_router(content_internal_router)
    app.state.internal_principal_key = TEST_KEY
    app.state.content_clock = FixedClock(datetime(2030, 1, 1, tzinfo=UTC))
    app.state.content_session_factory = lambda: Session(
        bind=connection, join_transaction_mode="create_savepoint"
    )
    if block_lookup is not None:
        app.state.block_lookup = block_lookup

    return TestClient(app)


def test_outbox_post_lifecycle_events_match_contract_schemas(
    session: Session,
    tmp_path: Path,
) -> None:
    clock = FixedClock(datetime(2030, 1, 1, 8, 0, tzinfo=UTC))
    storage = LocalMediaStorage(tmp_path)
    media_svc = MediaService(session, storage, ContentWritePolicy(), clock)
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (20, 20), "red").save(buf, format="PNG")
    uploaded = media_svc.upload(ContentPrincipal(1, "jti-1", 0), "POST", buf.getvalue())

    post_svc = PostLifecycleService(session, ContentWritePolicy(), clock)
    created = post_svc.create_post(
        ContentPrincipal(1, "jti-1", 0),
        PostInput(
            dish_name="Bún bò Huế",
            caption="Đậm đà",
            restaurant_name="Quán A",
            address="123 Cầu Giấy",
            latitude=21.03,
            longitude=105.79,
            images=[ImageInput(upload_id=uploaded.id, position=0)],
        ),
    )

    tag_id = session.execute(
        insert(tags).values(name="cay", name_normalized="cay").returning(tags.c.id)
    ).scalar_one()
    session.execute(insert(post_tags).values(post_id=created.id, tag_id=tag_id))

    post_svc.update_post(
        ContentPrincipal(1, "jti-1", 0),
        created.id,
        PostInput(caption="Nước dùng thơm ngon"),
    )
    post_svc.delete_post(ContentPrincipal(1, "jti-1", 0), created.id)
    # Idempotent repeat delete must not emit a duplicate PostDeleted event.
    post_svc.delete_post(ContentPrincipal(1, "jti-1", 0), created.id)

    rows = [
        dict(row)
        for row in session.execute(
            select(outbox).order_by(outbox.c.occurred_at.asc(), outbox.c.id.asc())
        ).mappings()
    ]
    assert [row["type"] for row in rows] == ["PostCreated", "PostUpdated", "PostDeleted"]

    for row in rows:
        envelope = _envelope_from_outbox_row(row)
        jsonschema.validate(envelope, _load_schema(str(row["type"])))

    created_data = rows[0]["data"]
    assert created_data["postId"] == str(created.id)
    assert created_data["authorId"] == "1"
    assert created_data["dishId"] == str(created.dish_id)
    assert created_data["dishName"] == "Bún bò Huế"
    assert created_data["firstImageUrl"] == f"/media/{uploaded.id}"
    assert created_data["restaurant"] == {
        "id": str(created.restaurant_id),
        "name": "Quán A",
        "address": "123 Cầu Giấy",
        "latitude": 21.03,
        "longitude": 105.79,
    }
    assert rows[1]["data"]["tags"] == ["cay"]
    assert rows[1]["data"]["caption"] == "Nước dùng thơm ngon"
    assert rows[2]["data"] == {"postId": str(created.id)}


def test_outbox_self_cooked_post_emits_null_restaurant_matching_schema(
    session: Session,
) -> None:
    clock = FixedClock(datetime(2030, 1, 1, 8, 30, tzinfo=UTC))
    post_svc = PostLifecycleService(session, ContentWritePolicy(), clock)
    created = post_svc.create_post(
        ContentPrincipal(1, "jti-1", 0),
        PostInput(dish_name="Thịt kho tàu", caption="Tự nấu tại nhà"),
    )
    post_svc.update_post(
        ContentPrincipal(1, "jti-1", 0),
        created.id,
        PostInput(caption="Nước dừa béo ngậy"),
    )

    rows = [
        dict(row)
        for row in session.execute(
            select(outbox).order_by(outbox.c.occurred_at.asc(), outbox.c.id.asc())
        ).mappings()
    ]
    assert [row["type"] for row in rows] == ["PostCreated", "PostUpdated"]
    for row in rows:
        jsonschema.validate(_envelope_from_outbox_row(row), _load_schema(str(row["type"])))
        assert row["data"]["dishId"] == str(created.dish_id)
        assert row["data"]["restaurant"] is None


def test_user_profile_updated_contract_sample_creates_uuid_grant(session: Session) -> None:
    bus = InMemoryBus()
    register_consumers(bus)
    sample = InMemoryBus.load_sample("UserProfileUpdated")

    bus.deliver(session, sample)
    avatar_uuid = UUID(str(sample.data["avatarMediaId"]))
    grant = (
        session.execute(
            select(profile_media_grants).where(profile_media_grants.c.media_id == avatar_uuid)
        )
        .mappings()
        .one()
    )
    assert grant["user_id"] == int(sample.data["userId"])
    assert grant["purpose"] == "AVATAR"
    assert grant["is_public"] is True


def test_internal_endpoints_fail_closed_503_without_signing_key(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INTERNAL_PRINCIPAL_KEY", raising=False)
    connection = session.connection()
    app = FastAPI()
    app.include_router(content_internal_router)
    app.state.content_session_factory = lambda: Session(
        bind=connection, join_transaction_mode="create_savepoint"
    )
    client = TestClient(app)
    resp = client.get("/internal/posts/1/visible", headers={"x-principal": sign_for_test(1)})
    assert resp.status_code == 503


def test_user_profile_updated_consumer_is_idempotent(session: Session) -> None:
    bus = InMemoryBus()
    register_consumers(bus)

    avatar_1 = uuid4()
    avatar_2 = uuid4()
    cover_1 = uuid4()
    event_id = uuid4()
    now = datetime(2030, 1, 1, 9, 0, tzinfo=UTC)

    ev_1 = Event(
        id=event_id,
        type="UserProfileUpdated",
        version=1,
        occurred_at=now,
        producer="identity",
        data={
            "userId": "1",
            "displayName": "An",
            "avatarMediaId": str(avatar_1),
            "coverMediaId": str(cover_1),
            "avatarUrl": f"/media/{avatar_1}",
            "publicProfileFields": ["displayName", "avatarUrl"],
        },
    )
    bus.deliver(session, ev_1)
    # Deliver exact duplicate event ID; must be ignored via processed_events.
    bus.deliver(session, ev_1)

    processed_count = session.execute(
        select(processed_events).where(
            processed_events.c.consumer == CONSUMER_NAME,
            processed_events.c.event_id == event_id,
        )
    ).all()
    assert len(processed_count) == 1

    grants = {
        row["media_id"]: dict(row)
        for row in session.execute(
            select(profile_media_grants).where(profile_media_grants.c.user_id == 1)
        ).mappings()
    }
    assert grants[avatar_1]["purpose"] == "AVATAR"
    assert grants[avatar_1]["is_public"] is True
    assert grants[cover_1]["purpose"] == "COVER"
    assert grants[cover_1]["is_public"] is False

    # Replace avatar with avatar_2 and grant coverUrl; avatar_1 grant must flip to False.
    bus.deliver(
        session,
        Event(
            id=uuid4(),
            type="UserProfileUpdated",
            version=1,
            occurred_at=datetime(2030, 1, 1, 9, 5, tzinfo=UTC),
            producer="identity",
            data={
                "userId": "1",
                "displayName": "An",
                "avatarMediaId": str(avatar_2),
                "coverMediaId": str(cover_1),
                "avatarUrl": f"/media/{avatar_2}",
                "publicProfileFields": ["avatarUrl", "coverUrl"],
            },
        ),
    )
    updated_grants = {
        row["media_id"]: dict(row)
        for row in session.execute(
            select(profile_media_grants).where(profile_media_grants.c.user_id == 1)
        ).mappings()
    }
    assert updated_grants[avatar_1]["is_public"] is False
    assert updated_grants[avatar_2]["is_public"] is True
    assert updated_grants[cover_1]["is_public"] is True


def test_internal_post_visible_endpoint(session: Session) -> None:
    class _FakeBlocks:
        def for_viewer(self, viewer_id: int) -> frozenset[int]:
            return frozenset({1}) if viewer_id == 2 else frozenset()

    client = _make_internal_client(session, block_lookup=_FakeBlocks())
    svc = PostLifecycleService(
        session, ContentWritePolicy(), FixedClock(datetime(2030, 1, 1, tzinfo=UTC))
    )
    created = svc.create_post(ContentPrincipal(1, "jti-1", 0), PostInput(dish_name="Phở"))
    session.flush()

    # Missing or invalid x-principal -> 401.
    assert client.get(f"/internal/posts/{created.id}/visible").status_code == 401
    assert (
        client.get(
            f"/internal/posts/{created.id}/visible",
            headers={"x-principal": "forged.header"},
        ).status_code
        == 401
    )

    headers = {"x-principal": sign_for_test(2)}
    missing = client.get("/internal/posts/999999/visible?viewer=2", headers=headers)
    assert missing.status_code == 404

    visible_to_3 = client.get(f"/internal/posts/{created.id}/visible?viewer=3", headers=headers)
    assert visible_to_3.status_code == 200
    assert visible_to_3.json() == {"visible": True, "authorId": "1"}

    blocked_for_2 = client.get(f"/internal/posts/{created.id}/visible?viewer=2", headers=headers)
    assert blocked_for_2.status_code == 200
    assert blocked_for_2.json() == {"visible": False, "authorId": "1"}


def test_internal_media_consume_endpoint(session: Session) -> None:
    client = _make_internal_client(session)
    now = datetime(2030, 1, 1, tzinfo=UTC)
    avatar_id = uuid4()
    post_id = uuid4()
    repo = MediaUploadRepository(session)
    for asset_id, purpose in ((avatar_id, "AVATAR"), (post_id, "POST")):
        repo.create(
            MediaAssetRecord(
                id=asset_id,
                owner_id=1,
                purpose=purpose,
                state="PENDING",
                provider="local",
                storage_key=f"{asset_id}.jpg",
                url=f"/media/{asset_id}",
                input_size_bytes=100,
                stored_size_bytes=80,
                mime_type="image/jpeg",
                width=100,
                height=100,
                created_at=now,
                expires_at=datetime(2030, 1, 2, tzinfo=UTC),
                consumed_at=None,
                deleted_at=None,
            )
        )
    session.flush()

    # Missing / invalid x-principal -> 401.
    assert (
        client.post(
            "/internal/media/consume",
            json={"uploadId": str(avatar_id), "ownerId": "1", "purpose": "AVATAR"},
        ).status_code
        == 401
    )

    headers = {"x-principal": sign_for_test(1)}
    wrong_purpose = client.post(
        "/internal/media/consume",
        headers=headers,
        json={"uploadId": str(post_id), "ownerId": "1", "purpose": "AVATAR"},
    )
    assert wrong_purpose.status_code == 422
    assert wrong_purpose.json() == {"code": "VALIDATION_FAILED", "detailCode": "IMAGE_PURPOSE"}

    wrong_owner = client.post(
        "/internal/media/consume",
        headers=headers,
        json={"uploadId": str(avatar_id), "ownerId": "2", "purpose": "AVATAR"},
    )
    assert wrong_owner.status_code == 422
    assert wrong_owner.json() == {"code": "VALIDATION_FAILED", "detailCode": "IMAGE_INVALID"}

    ok = client.post(
        "/internal/media/consume",
        headers=headers,
        json={"uploadId": str(avatar_id), "ownerId": "1", "purpose": "AVATAR"},
    )
    assert ok.status_code == 200
    assert ok.json() == {"mediaId": str(avatar_id), "url": f"/media/{avatar_id}"}

    grant = (
        session.execute(
            select(profile_media_grants).where(profile_media_grants.c.media_id == avatar_id)
        )
        .mappings()
        .one()
    )
    assert grant["user_id"] == 1
    assert grant["purpose"] == "AVATAR"
    assert grant["is_public"] is False


def test_trending_falls_back_to_latest_on_error_and_timeout(session: Session) -> None:
    clock = FixedClock(datetime(2030, 1, 1, tzinfo=UTC))
    created = PostLifecycleService(session, ContentWritePolicy(), clock).create_post(
        ContentPrincipal(1, "jti-1", 0), PostInput(dish_name="Bún đậu")
    )

    class _FailingTrending:
        def fetch_posts(
            self,
            *,
            run_id: int | None,
            after_score: Decimal | None,
            after_post_id: int | None,
            first: int,
            excluded_user_ids: Collection[int] = (),
        ) -> TrendingPage:
            _ = (run_id, after_score, after_post_id, first, excluded_user_ids)
            raise IntegrationError("discovery unavailable")

    class _SlowTrending:
        def fetch_posts(
            self,
            *,
            run_id: int | None,
            after_score: Decimal | None,
            after_post_id: int | None,
            first: int,
            excluded_user_ids: Collection[int] = (),
        ) -> TrendingPage:
            _ = (run_id, after_score, after_post_id, first, excluded_user_ids)
            time.sleep(0.06)
            return TrendingPage(
                run_id=99,
                items=[TrendingItem(post_id=created.id, score=Decimal("10.0"))],
                has_next_page=False,
            )

    # Error fallback
    err_page = FeedQueryService(session, trending_lookup=_FailingTrending()).trending(
        PageRequest.of(10), None
    )
    assert [edge.node.id for edge in err_page.edges] == [created.id]

    # Timeout fallback (> trending_timeout_s)
    slow_page = FeedQueryService(
        session, trending_lookup=_SlowTrending(), trending_timeout_s=0.02
    ).trending(PageRequest.of(10), None)
    assert [edge.node.id for edge in slow_page.edges] == [created.id]

    # HTTP InternalClient 503 fallback via InternalTrendingLookup
    class _DummyVerifier(SessionVerifier):
        def verify_session(self, raw_token: str) -> Principal:
            _ = raw_token
            return Principal(1, uuid4(), 0)

    class _DummyScope(RequestScope):
        @property
        def session_verifier(self) -> SessionVerifier:
            return _DummyVerifier()

    ctx = RequestContext(
        Principal(1, uuid4(), 0),
        _DummyScope(),
        clock,
        request_id="req-trending-503",
    )
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(503, json={"code": "INTEGRATION_UNAVAILABLE"})
    )
    internal_client = InternalClient(
        "http://discovery.internal", timeout_s=0.3, signing_key=TEST_KEY, transport=transport
    )
    http_fallback_page = FeedQueryService(
        session, trending_lookup=InternalTrendingLookup(internal_client, ctx=ctx)
    ).trending(PageRequest.of(10), None)
    assert [edge.node.id for edge in http_fallback_page.edges] == [created.id]
