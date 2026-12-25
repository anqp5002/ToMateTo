"""Integration tests for Discovery read models, idempotent consumers, and internal API."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from tests.support.factories import insert_dish, insert_post

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.events import Event
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import TEST_KEY, Principal, sign_guest_read, verify
from tomateto.service_kit.stream import InMemoryStreamTransport
from tomateto.service_kit.testing import InMemoryBus, sign_for_test
from tomateto.services.discovery.business.assistant_service import AssistantService
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.consumers import DiscoveryEventConsumer, register_consumers
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion
from tomateto.services.discovery.internal_api import get_trending_service
from tomateto.services.discovery.internal_api import router as discovery_internal_router


def _make_event(
    event_type: str,
    data: dict[str, object],
    *,
    producer: str = "content",
    occurred_at: datetime | None = None,
) -> Event:
    return Event(
        id=uuid4(),
        type=event_type,
        version=1,
        occurred_at=occurred_at or datetime.now(tz=UTC),
        producer=producer,
        data=data,
    )


def _processed_count(session: Session, event_id: object) -> int:
    count = session.scalar(
        text(
            "SELECT count(*) FROM processed_events "
            "WHERE consumer = 'discovery' AND event_id = :event_id"
        ),
        {"event_id": event_id},
    )
    return int(count or 0)


def test_consumers_are_idempotent_across_all_seven_event_types(session: Session) -> None:
    blocked_calls: list[tuple[int, int, bool]] = []
    bus = InMemoryBus()
    consumer = register_consumers(
        bus,
        on_user_blocked=lambda blocker, blocked, flag: blocked_calls.append(
            (blocker, blocked, flag)
        ),
    )
    rm = ReadModelRepository(session)

    # 1. PostCreated (delivered twice via InMemoryBus -> processed once)
    created = InMemoryBus.load_sample("PostCreated")
    bus.deliver(session, created)
    bus.deliver(session, created)
    assert _processed_count(session, created.id) == 1
    doc = rm.get_search_document(501)
    assert doc is not None
    assert doc.dish_name == "Bún bò"
    assert doc.caption == "Bún bò thơm ngon"
    assert doc.restaurant_id == 7

    # 2. PostUpdated (delivered twice -> updated once, duplicate ignored)
    updated = InMemoryBus.load_sample("PostUpdated")
    assert consumer.handle(session, updated) is True
    assert consumer.handle(session, updated) is False
    assert _processed_count(session, updated.id) == 1
    updated_doc = rm.get_search_document(501)
    assert updated_doc is not None
    assert updated_doc.caption == "Bún bò Huế đậm vị"

    # 3. PostLiked (liked=True twice -> 1 row; then liked=False -> removed)
    liked = InMemoryBus.load_sample("PostLiked")
    assert consumer.handle(session, liked) is True
    assert consumer.handle(session, liked) is False
    assert rm.count_engagement(501, "LIKE") == 1
    unliked = _make_event(
        "PostLiked",
        {"postId": "501", "likerId": "30", "authorId": "12", "liked": False},
        producer="social",
    )
    assert consumer.handle(session, unliked) is True
    assert consumer.handle(session, unliked) is False
    assert rm.count_engagement(501, "LIKE") == 0

    # 4. PostSaved (saved=True twice -> 1 row; then saved=False -> removed)
    saved = _make_event(
        "PostSaved",
        {"postId": "501", "saverId": "30", "authorId": "12", "saved": True},
        producer="social",
    )
    assert consumer.handle(session, saved) is True
    assert consumer.handle(session, saved) is False
    assert rm.count_engagement(501, "SAVE") == 1
    unsaved = _make_event(
        "PostSaved",
        {"postId": "501", "saverId": "30", "authorId": "12", "saved": False},
        producer="social",
    )
    assert consumer.handle(session, unsaved) is True
    assert rm.count_engagement(501, "SAVE") == 0

    # 5. UserProfileUpdated (delivered twice -> processed once)
    profile_updated = InMemoryBus.load_sample("UserProfileUpdated")
    assert consumer.handle(session, profile_updated) is True
    assert consumer.handle(session, profile_updated) is False
    assert _processed_count(session, profile_updated.id) == 1

    # 6. UserBlocked (delivered twice -> callback fires once)
    user_blocked = InMemoryBus.load_sample("UserBlocked")
    bus.deliver(session, user_blocked)
    bus.deliver(session, user_blocked)
    assert _processed_count(session, user_blocked.id) == 1
    assert blocked_calls == [(12, 30, True)]

    # 7. PostDeleted (also clears engagement + trending snapshots, idempotent)
    assert consumer.handle(session, _make_event("PostLiked", dict(liked.data), producer="social"))
    assert rm.count_engagement(501, "LIKE") == 1
    deleted = InMemoryBus.load_sample("PostDeleted")
    assert consumer.handle(session, deleted) is True
    assert consumer.handle(session, deleted) is False
    # A late update with its own event ID must not reinsert deleted search results.
    assert consumer.handle(
        session, _make_event("PostUpdated", dict(updated.data), producer="content")
    )
    assert consumer.handle(session, _make_event("PostLiked", dict(liked.data), producer="social"))
    assert rm.get_search_document(501) is None
    assert rm.count_engagement(501, "LIKE") == 0


def test_search_nearby_and_ai_read_from_local_read_models(session: Session) -> None:
    now = datetime.now(tz=UTC)
    bus = InMemoryBus()
    register_consumers(bus)

    # Populate ONLY via events (nothing inserted into posts/dishes/restaurants/likes).
    bus.deliver(
        session,
        _make_event(
            "PostCreated",
            {
                "postId": "8101",
                "authorId": "1",
                "dishId": "9101",
                "dishName": "Bún chả Hà Nội",
                "caption": "Thịt nướng than hoa thơm lừng",
                "tags": ["ha-noi"],
                "restaurant": {
                    "id": "7101",
                    "name": "Quán Gần Hồ",
                    "address": "12 Hàng Mành",
                    "latitude": 21.0285,
                    "longitude": 105.8542,
                },
                "firstImageUrl": "/media/r1",
                "isHidden": False,
                "createdAt": (now - timedelta(hours=2)).isoformat(),
            },
            occurred_at=now - timedelta(hours=2),
        ),
    )
    bus.deliver(
        session,
        _make_event(
            "PostCreated",
            {
                "postId": "8102",
                "authorId": "2",
                "dishId": "9102",
                "dishName": "Bún chả Xa",
                "caption": "Xa trung tâm",
                "tags": [],
                "restaurant": {
                    "id": "7102",
                    "name": "Quán Rất Xa",
                    "address": "Quận 1",
                    "latitude": 10.7769,
                    "longitude": 106.7009,
                },
                "firstImageUrl": None,
                "isHidden": False,
                "createdAt": (now - timedelta(hours=1)).isoformat(),
            },
            occurred_at=now - timedelta(hours=1),
        ),
    )

    search_repo = SearchRepository(session)
    search_svc = DiscoverySearchService(search_repo)
    hits = search_svc.search(
        "bun cha ha noi", PageRequest(first=10), 1, excluded_user_ids=frozenset()
    )
    assert {(hit.kind, hit.item_id) for hit in hits.items} == {("DISH", 9101), ("POST", 8101)}

    nearby = search_repo.find_nearby(21.0285, 105.8542, radius_meters=5000)
    assert [item.restaurant_id for item in nearby] == [7101]

    details = SearchDetailsRepository(session).list_restaurants([7101])
    assert details[7101].name == "Quán Gần Hồ"
    assert details[7101].address == "12 Hàng Mành"

    adapter = AiAdapterFake(AiCompletion("Đề xuất", post_ids=(8101,)))
    assistant = AssistantService(
        session,
        FixedClock(now),
        adapter,
        WriteAuthorizationPolicy(),
        nearby_reader=search_repo,
        excluded_user_ids=frozenset(),
    )
    reply = assistant.ask(
        "Gợi ý gần đây",
        None,
        Principal(1, uuid4(), 0),
        location=(21.0285, 105.8542),
    )
    assert reply.message.status == "OK"
    assert "Bún chả Hà Nội" in reply.message.content
    assert [p.post_id for p in adapter.calls[0].posts] == [8101]


def test_internal_trending_posts_requires_principal_and_paginates(session: Session) -> None:
    app = FastAPI()
    app.state.internal_principal_key = TEST_KEY
    app.include_router(discovery_internal_router)
    trending = TrendingService(session)
    app.dependency_overrides[get_trending_service] = lambda: trending
    client = TestClient(app)

    # Missing or invalid x-principal -> 401 UNAUTHENTICATED
    unauth = client.get("/internal/trending/posts")
    assert unauth.status_code == 401
    assert unauth.json() == {"code": "UNAUTHENTICATED"}

    bad_auth = client.get("/internal/trending/posts", headers={"x-principal": "forged.token"})
    assert bad_auth.status_code == 401
    assert bad_auth.json() == {"code": "UNAUTHENTICATED"}

    target = "/internal/trending/posts?first=3"
    guest = sign_guest_read(target, "guest-test", TEST_KEY)
    guest_headers = {"x-principal": guest, "x-request-id": "guest-test"}
    assert verify(guest, TEST_KEY) is None
    assert client.get(target, headers=guest_headers).status_code == 200
    assert client.get(target + "0", headers=guest_headers).status_code == 401
    assert client.get(target, headers={**guest_headers, "x-request-id": "other"}).status_code == 401

    headers = {"x-principal": sign_for_test(1)}

    # Empty state when no trending run has been published yet
    empty_resp = client.get("/internal/trending/posts", headers=headers)
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {
        "runId": None,
        "items": [],
        "endCursor": None,
        "hasNextPage": False,
    }

    # Publish a run populated via Discovery consumers (backing dish/post rows for Sprint A FK).
    now = datetime.now(tz=UTC)
    consumer = DiscoveryEventConsumer()
    conn = session.connection()
    d1 = insert_dish(conn, name="Món 9201")
    d2 = insert_dish(conn, name="Món 9202")
    p1 = insert_post(conn, user_id=1, dish_id=d1, created_at=now - timedelta(hours=3))
    p2 = insert_post(conn, user_id=1, dish_id=d2, created_at=now - timedelta(hours=3))
    for pid, did, likes_count in ((p1, d1, 2), (p2, d2, 1)):
        consumer.handle(
            session,
            _make_event(
                "PostCreated",
                {
                    "postId": str(pid),
                    "authorId": "1",
                    "dishId": str(did),
                    "dishName": f"Món {did}",
                    "caption": None,
                    "tags": [],
                    "restaurant": None,
                    "firstImageUrl": None,
                    "isHidden": False,
                    "createdAt": (now - timedelta(hours=3)).isoformat(),
                },
                occurred_at=now - timedelta(hours=3),
            ),
        )
        for liker in range(10, 10 + likes_count):
            consumer.handle(
                session,
                _make_event(
                    "PostLiked",
                    {
                        "postId": str(pid),
                        "likerId": str(liker),
                        "authorId": "1",
                        "liked": True,
                    },
                    producer="social",
                    occurred_at=now - timedelta(hours=1),
                ),
            )
    trending.refresh_trending_snapshot(now)

    page1 = client.get("/internal/trending/posts?first=1", headers=headers)
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["runId"] is not None
    assert body1["items"] == [{"postId": str(p1), "score": "2"}]
    assert body1["hasNextPage"] is True
    assert body1["endCursor"] is not None

    page2 = client.get(
        f"/internal/trending/posts?runId={body1['runId']}&after={body1['endCursor']}&first=1",
        headers=headers,
    )
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["runId"] == body1["runId"]
    assert body2["items"] == [{"postId": str(p2), "score": "1"}]
    assert body2["hasNextPage"] is False

    bad_run = client.get("/internal/trending/posts?runId=abc", headers=headers)
    assert bad_run.status_code in (400, 422)
    assert bad_run.json()["code"] == "VALIDATION_FAILED"


def test_discovery_runner_delivers_once_with_same_consumer_key(session: Session) -> None:
    transport = InMemoryStreamTransport()
    runner = ConsumerRunner(
        consumer="discovery",
        session_factory=sessionmaker(
            bind=session.connection(), join_transaction_mode="create_savepoint"
        ),
        transport=transport,
    )
    register_consumers(runner)
    event = InMemoryBus.load_sample("PostCreated")
    transport.publish(event)
    transport.publish(event)
    assert runner.run_once() == 1
    assert _processed_count(session, event.id) == 1
    assert ReadModelRepository(session).get_search_document(501) is not None


def test_invalid_envelope_does_not_consume_event_id(session: Session) -> None:
    event = InMemoryBus.load_sample("PostCreated")
    consumer = DiscoveryEventConsumer()
    for invalid in (replace(event, version=2), replace(event, producer="social")):
        with pytest.raises(ValueError, match="event contract"):
            consumer.handle(session, invalid)
    assert _processed_count(session, event.id) == 0
    assert consumer.handle(session, event)


def test_out_of_order_post_cannot_expose_a_hidden_update(session: Session) -> None:
    consumer = DiscoveryEventConsumer()
    updated = InMemoryBus.load_sample("PostUpdated")
    created = InMemoryBus.load_sample("PostCreated")
    assert consumer.handle(session, replace(updated, data={**updated.data, "isHidden": True}))
    assert consumer.handle(session, created)
    doc = ReadModelRepository(session).get_search_document(501)
    assert doc and doc.is_hidden and doc.caption == updated.data["caption"]


def test_string_false_is_not_a_block_event(session: Session) -> None:
    event = InMemoryBus.load_sample("UserBlocked")
    with pytest.raises(ValueError, match="blocked"), session.begin_nested():
        DiscoveryEventConsumer().handle(
            session, replace(event, data={**event.data, "blocked": "false"})
        )
    assert _processed_count(session, event.id) == 0
