"""Unit tests for `stream.py`, `relay.py`, and `consumer_runner.py` (no Redis required)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.events import Event
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import InMemoryStreamTransport, stream_name_for

FIXED_NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)


class _FakeMappingsResult:
    def __init__(self, rows: list[dict[str, Any]], scalar_value: Any = None) -> None:
        self._rows = rows
        self._scalar = scalar_value

    def mappings(self) -> _FakeMappingsResult:
        return self

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _FakeOutboxStore:
    def __init__(self) -> None:
        self.outbox: list[dict[str, Any]] = []
        self.processed: set[tuple[str, UUID]] = set()

    def add(self, event_type: str, producer: str, data: dict[str, Any]) -> UUID:
        event_id = uuid4()
        self.outbox.append(
            {
                "id": event_id,
                "type": event_type,
                "version": 1,
                "producer": producer,
                "occurred_at": FIXED_NOW,
                "data": data,
                "published_at": None,
            }
        )
        return event_id


class _FakeSession:
    def __init__(self, store: _FakeOutboxStore) -> None:
        self._store = store
        self._pending_processed: set[tuple[str, UUID]] = set()
        self._pending_published: list[tuple[UUID, datetime]] = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeMappingsResult:
        sql = str(stmt)
        args = params or {}
        if "FROM outbox" in sql:
            pending = [row for row in self._store.outbox if row["published_at"] is None]
            pending.sort(key=lambda r: (r["occurred_at"], r["id"]))
            limit = int(args.get("limit", len(pending)))
            return _FakeMappingsResult(pending[:limit])
        if "UPDATE outbox" in sql:
            self._pending_published.append((args["id"], args["published_at"]))
            return _FakeMappingsResult([])
        if "INSERT INTO processed_events" in sql:
            key = (str(args["consumer"]), args["event_id"])
            if key in self._store.processed or key in self._pending_processed:
                return _FakeMappingsResult([], scalar_value=None)
            self._pending_processed.add(key)
            return _FakeMappingsResult([], scalar_value=args["event_id"])
        raise AssertionError(f"Unexpected SQL: {sql}")

    def commit(self) -> None:
        self.committed = True
        for event_id, published_at in self._pending_published:
            for row in self._store.outbox:
                if row["id"] == event_id:
                    row["published_at"] = published_at
        self._store.processed.update(self._pending_processed)
        self._pending_published.clear()
        self._pending_processed.clear()

    def rollback(self) -> None:
        self.rolled_back = True
        self._pending_published.clear()
        self._pending_processed.clear()

    def close(self) -> None:
        self.closed = True


def test_stream_name_uses_type_suffix() -> None:
    assert stream_name_for("PostLiked") == "tomateto:events:PostLiked"


def test_outbox_relay_publishes_three_rows_and_skips_published_on_rerun() -> None:
    store = _FakeOutboxStore()
    store.add("PostLiked", "social", {"postId": "1"})
    store.add("PostLiked", "social", {"postId": "2"})
    store.add("PostSaved", "social", {"postId": "3"})

    sessions: list[_FakeSession] = []

    def make_session() -> Session:
        sess = _FakeSession(store)
        sessions.append(sess)
        return cast(Session, sess)

    transport = InMemoryStreamTransport()
    relay = OutboxRelay(make_session, transport, clock=FixedClock(FIXED_NOW))

    assert relay.run_once() == 3
    assert sessions[0].committed is True
    assert sessions[0].closed is True
    assert len(transport.messages_for("PostLiked")) == 2
    assert len(transport.messages_for("PostSaved")) == 1
    assert all(row["published_at"] == FIXED_NOW for row in store.outbox)

    # Second run sees no unpublished rows.
    assert relay.run_once() == 0
    assert len(transport.messages_for("PostLiked")) == 2


def test_consumer_runner_processes_once_and_acks_with_in_memory_transport() -> None:
    store = _FakeOutboxStore()
    transport = InMemoryStreamTransport()

    def make_session() -> Session:
        return cast(Session, _FakeSession(store))

    runner = ConsumerRunner(
        consumer="notification",
        session_factory=make_session,
        transport=transport,
    )
    handled: list[str] = []
    runner.subscribe({"PostLiked"}, lambda _s, ev: handled.append(str(ev.data["postId"])))

    ev1 = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=FIXED_NOW,
        producer="social",
        data={"postId": "501"},
    )
    ev2 = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=FIXED_NOW,
        producer="social",
        data={"postId": "502"},
    )
    transport.publish(ev1)
    transport.publish(ev2)

    assert runner.run_once() == 2
    assert handled == ["501", "502"]
    assert transport.pending_ids("PostLiked", "notification") == set()

    # Duplicate event with same event.id published again is skipped by handle_once.
    transport.publish(ev1)
    assert runner.run_once() == 0
    assert handled == ["501", "502"]
    assert transport.pending_ids("PostLiked", "notification") == set()


def test_consumer_runner_does_not_ack_and_rolls_back_on_handler_error() -> None:
    store = _FakeOutboxStore()
    transport = InMemoryStreamTransport()
    last_session: list[_FakeSession] = []

    def make_session() -> Session:
        sess = _FakeSession(store)
        last_session.append(sess)
        return cast(Session, sess)

    runner = ConsumerRunner(
        consumer="discovery",
        session_factory=make_session,
        transport=transport,
    )

    def failing(_s: Session, _ev: Event) -> None:
        raise RuntimeError("boom")

    runner.subscribe({"PostCreated"}, failing)
    ev = Event(
        id=uuid4(),
        type="PostCreated",
        version=1,
        occurred_at=FIXED_NOW,
        producer="content",
        data={"postId": "9"},
    )
    msg_id = transport.publish(ev)

    with pytest.raises(RuntimeError, match="boom"):
        runner.run_once()

    assert last_session[0].rolled_back is True
    assert last_session[0].committed is False
    assert last_session[0].closed is True
    assert transport.pending_ids("PostCreated", "discovery") == {msg_id}
