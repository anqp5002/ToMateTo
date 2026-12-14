from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, text
from sqlalchemy.orm import Session, sessionmaker

from tomateto.presentation.graphql.context import RequestContext
from tomateto.service_kit.events import Event, InMemoryBus, event_tables, handle_once, publish
from tomateto.service_kit.internal_client import FakeInternalClient
from tomateto.service_kit.principal import TEST_KEY, sign_for_test, verify
from tomateto.services.discovery.app import create_app
from tomateto.services.discovery.consumers import consume_event, subscribe
from tomateto.services.discovery.dataaccess.projections import (
    blocks,
    likes,
    metadata,
    profiles,
    search_documents,
)


@pytest.fixture()
def projection_tables(db_connection: Connection) -> None:
    metadata.create_all(db_connection)
    outbox, _ = event_tables()
    outbox.metadata.create_all(db_connection)


def test_outbox_rolls_back_with_the_business_transaction(
    db_session: Session,
    projection_tables: None,
) -> None:
    outbox, processed = event_tables()
    sample = InMemoryBus.load_sample("PostCreated")
    event = publish(db_session, sample.type, sample.data, producer=sample.producer)
    assert db_session.scalar(select(outbox.c.producer).where(outbox.c.id == event.id)) == "content"
    db_session.rollback()
    assert db_session.scalar(select(outbox.c.id).where(outbox.c.id == event.id)) is None
    attempts: list[Event] = []

    def project(session: Session, received: Event) -> None:
        attempts.append(received)
        session.execute(text("SELECT 1"))
        if len(attempts) == 1:
            raise RuntimeError("temporary failure")

    with pytest.raises(RuntimeError, match="temporary failure"):
        handle_once(db_session, event, project)
    assert (
        db_session.scalar(select(processed.c.event_id).where(processed.c.event_id == event.id))
        is None
    )
    assert handle_once(db_session, event, project)
    assert not handle_once(db_session, event, project)
    assert attempts == [event, event]


def test_shared_event_is_delivered_once_per_consumer(
    db_session: Session, projection_tables: None
) -> None:
    sample = InMemoryBus.load_sample("PostLiked")
    event = publish(db_session, sample.type, sample.data, producer=sample.producer)
    received: list[Event] = []

    class Notification:
        consumer_name = "notification"

        def __call__(self, session: Session, value: Event) -> None:
            received.append(value)

    notification = Notification()
    assert consume_event(db_session, event)
    assert handle_once(db_session, event, notification)
    assert not consume_event(db_session, event)
    assert not handle_once(db_session, event, notification)
    outbox, processed = event_tables()
    assert outbox.schema == processed.schema == "public"
    assert db_session.scalar(select(outbox.c.producer).where(outbox.c.id == event.id)) == "social"
    assert set(
        db_session.scalars(select(processed.c.consumer).where(processed.c.event_id == event.id))
    ) == {"discovery", "notification"}
    assert received == [event]


def test_consumer_projects_and_handles_duplicates_out_of_order(
    db_session: Session,
    projection_tables: None,
) -> None:
    bus = InMemoryBus()
    subscribe(bus)
    created = InMemoryBus.load_sample("PostCreated")
    bus.deliver(db_session, created)
    assert not consume_event(db_session, created)

    updated_at = created.occurred_at + timedelta(seconds=2)
    newer = replace(
        InMemoryBus.load_sample("PostUpdated"),
        occurred_at=updated_at,
        data={**created.data, "caption": "Mô tả mới"},
    )
    assert consume_event(db_session, newer)
    assert consume_event(
        db_session,
        replace(
            newer,
            id=uuid4(),
            occurred_at=created.occurred_at,
            data={**created.data, "caption": "Cũ"},
        ),
    )
    assert db_session.scalar(select(search_documents.c.caption)) == "Mô tả mới"
    assert consume_event(db_session, InMemoryBus.load_sample("PostDeleted"))
    assert consume_event(db_session, replace(newer, id=uuid4()))
    assert db_session.scalar(select(search_documents.c.is_deleted)) is True

    for kind, table, column in (
        ("UserProfileUpdated", profiles, profiles.c.display_name),
        ("UserBlocked", blocks, blocks.c.active),
        ("PostLiked", likes, likes.c.active),
    ):
        event = InMemoryBus.load_sample(kind)
        assert consume_event(db_session, event)
        assert not consume_event(db_session, event)
        assert len(db_session.execute(select(table)).all()) == 1
        assert db_session.scalar(select(column)) is not None


def test_visibility_update_clears_private_profile_fields(
    db_session: Session, projection_tables: None
) -> None:
    event = InMemoryBus.load_sample("UserProfileUpdated")
    assert consume_event(db_session, event)
    assert db_session.scalar(select(profiles.c.display_name)) == event.data["displayName"]
    hidden = replace(
        event,
        id=uuid4(),
        occurred_at=event.occurred_at + timedelta(seconds=1),
        data={**event.data, "publicProfileFields": []},
    )
    assert consume_event(db_session, hidden)
    row = db_session.execute(select(profiles.c.display_name, profiles.c.avatar_url)).one()
    assert tuple(row) == (None, None)


def test_subgraph_search_reads_projected_posts_and_checks_signed_identity(
    db_connection: Connection,
    db_session: Session,
    projection_tables: None,
) -> None:
    created = InMemoryBus.load_sample("PostCreated")
    consume_event(db_session, created)
    db_session.commit()
    sessions = sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint")
    social = FakeInternalClient()
    social.set_response("GET", "/internal/blocks/30", {"excludedUserIds": ["12"]})
    api = create_app(make_session=sessions, principal_key=TEST_KEY, block_client=social)
    body = {"query": '{ search(query:"Banh mi", type:POST) { edges { node { post { id } } } } }'}
    with TestClient(api) as client:
        visible = client.post("/graphql", json=body).json()
        assert visible["data"]["search"]["edges"] == [{"node": {"post": {"id": "501"}}}]
        auth = {"x-principal": sign_for_test(30)}
        filtered = client.post("/graphql", headers=auth, json=body).json()
        assert filtered["data"]["search"]["edges"] == []
        rejected = client.post("/graphql", headers={"x-principal": "invalid"}, json=body).json()
        assert rejected["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"


def test_subgraph_verifies_bearer_through_identity_and_signs_for_social(
    db_connection: Connection, db_session: Session, projection_tables: None
) -> None:
    created = InMemoryBus.load_sample("PostCreated")
    assert consume_event(db_session, replace(created, data={**created.data, "authorId": "30"}))
    db_session.commit()
    sessions = sessionmaker(bind=db_connection, join_transaction_mode="create_savepoint")
    verified: list[dict[str, Any]] = []
    block_queries: list[str] = []

    class Identity(FakeInternalClient):
        def post(self, path: str, body: dict[str, Any], *, ctx: RequestContext) -> dict[str, Any]:
            assert path == "/internal/auth/verify"
            assert (
                ctx.request is not None
                and ctx.request.headers["x-request-id"] == "request-transition"
            )
            verified.append(body)
            return super().post(path, body, ctx=ctx)

    class Social(FakeInternalClient):
        def get(self, path: str, *, ctx: RequestContext) -> dict[str, Any]:
            assert (
                ctx.request is not None
                and ctx.request.headers["x-request-id"] == "request-transition"
            )
            principal = verify(ctx.principal_header, TEST_KEY)
            assert principal is not None and principal.user_id == 12 and principal.version == 3
            block_queries.append(path)
            return super().get(path, ctx=ctx)

    api = create_app(
        make_session=sessions,
        principal_key=TEST_KEY,
        block_client=Social(),
        identity_client=Identity(),
    )
    headers = {"Authorization": "Bearer fixture-only", "X-Request-Id": "request-transition"}
    body = {"query": '{ search(query:"Banh mi", type:POST) { edges { node { post { id } } } } }'}
    with TestClient(api) as client:
        filtered = client.post("/graphql", headers=headers, json=body).json()
        assert filtered["data"]["search"]["edges"] == []
        rejected = client.post(
            "/graphql", headers={**headers, "x-principal": "invalid"}, json=body
        ).json()
        assert rejected["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    assert verified == [{"token": "fixture-only"}]
    assert block_queries == ["/internal/blocks/12"]


def test_subgraph_fails_closed_without_key(
    db_connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INTERNAL_PRINCIPAL_KEY", raising=False)
    with TestClient(create_app(make_session=sessionmaker(bind=db_connection))) as client:
        response = client.post("/graphql", json={"query": "{ __typename }"})
        assert response.status_code == 503
        assert response.json()["detail"] == {"code": "INTEGRATION_UNAVAILABLE"}
