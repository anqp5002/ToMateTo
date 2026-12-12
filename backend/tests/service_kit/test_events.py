"""Tests for `tomateto.service_kit.events` (`Event`, `publish`, `handle_once`)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, handle_once, publish


class _RecordingSession:
    def __init__(self, *, scalar_result: Any = None) -> None:
        self.executed: list[tuple[str, dict[str, Any]]] = []
        self.committed = False
        self._scalar_result = scalar_result

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        self.executed.append((str(stmt), dict(params or {})))
        return _FakeResult(self._scalar_result)

    def commit(self) -> None:
        self.committed = True


class _FakeResult:
    def __init__(self, scalar_result: Any) -> None:
        self._scalar_result = scalar_result

    def scalar_one_or_none(self) -> Any:
        return self._scalar_result


def test_event_envelope_round_trip() -> None:
    event_id = uuid4()
    raw = {
        "id": str(event_id),
        "type": "PostLiked",
        "version": 1,
        "occurredAt": "2026-12-10T08:00:00Z",
        "producer": "social",
        "data": {"postId": "501", "liked": True},
    }
    event = Event.from_dict(raw)

    assert event.id == event_id
    assert event.occurred_at == datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
    assert event.to_dict() == raw


def test_publish_writes_outbox_without_committing() -> None:
    fake = _RecordingSession()
    event = publish(
        cast(Session, fake),
        "PostLiked",
        {"postId": "501"},
        producer="social",
    )

    assert not fake.committed
    assert len(fake.executed) == 1
    sql, params = fake.executed[0]
    assert "INSERT INTO outbox" in sql
    assert params["id"] == event.id
    assert params["type"] == "PostLiked"
    assert params["version"] == 1
    assert params["producer"] == "social"
    assert params["data"] == {"postId": "501"}


def test_publish_and_handle_once_validate_inputs() -> None:
    fake = cast(Session, _RecordingSession())
    with pytest.raises(ValueError, match="type"):
        publish(fake, "  ", {}, producer="social")
    with pytest.raises(ValueError, match="producer"):
        publish(fake, "PostLiked", {}, producer="")
    with pytest.raises(ValueError, match="version"):
        publish(fake, "PostLiked", {}, producer="social", version=0)

    event = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=datetime.now(tz=UTC),
        producer="social",
        data={},
    )
    with pytest.raises(ValueError, match="Consumer"):
        handle_once(fake, event, lambda _s, _e: None, consumer=" ")


def _ensure_outbox_tables_for_session(session: Session) -> None:
    has_outbox = session.execute(text("SELECT to_regclass('outbox')")).scalar_one() is not None
    has_processed = (
        session.execute(text("SELECT to_regclass('processed_events')")).scalar_one() is not None
    )
    if not has_outbox:
        session.execute(
            text(
                """
                CREATE TEMP TABLE outbox (
                    id uuid PRIMARY KEY,
                    type text NOT NULL,
                    version integer NOT NULL,
                    producer text NOT NULL,
                    occurred_at timestamptz NOT NULL,
                    data jsonb NOT NULL,
                    published_at timestamptz NULL
                ) ON COMMIT DROP
                """
            )
        )
    if not has_processed:
        session.execute(
            text(
                """
                CREATE TEMP TABLE processed_events (
                    consumer text NOT NULL,
                    event_id uuid NOT NULL,
                    processed_at timestamptz NOT NULL,
                    PRIMARY KEY (consumer, event_id)
                ) ON COMMIT DROP
                """
            )
        )


def test_publish_and_handle_once_postgres_idempotency(db_session: Session) -> None:
    _ensure_outbox_tables_for_session(db_session)

    event = publish(
        db_session,
        "PostLiked",
        {"postId": "501", "likerId": "30", "authorId": "12", "liked": True},
        producer="social",
    )

    row = (
        db_session.execute(
            text(
                "SELECT id, type, version, producer, data, published_at "
                "FROM outbox WHERE id = :id"
            ),
            {"id": event.id},
        )
        .mappings()
        .one()
    )
    assert UUID(str(row["id"])) == event.id
    assert row["type"] == "PostLiked"
    assert row["version"] == 1
    assert row["producer"] == "social"
    assert row["data"] == {"postId": "501", "likerId": "30", "authorId": "12", "liked": True}
    assert row["published_at"] is None

    handled_by_noti: list[UUID] = []
    assert (
        handle_once(
            db_session,
            event,
            lambda _s, ev: handled_by_noti.append(ev.id),
            consumer="notification",
        )
        is True
    )
    assert (
        handle_once(
            db_session,
            event,
            lambda _s, ev: handled_by_noti.append(ev.id),
            consumer="notification",
        )
        is False
    )
    assert handled_by_noti == [event.id]

    handled_by_discovery: list[UUID] = []
    assert (
        handle_once(
            db_session,
            event,
            lambda _s, ev: handled_by_discovery.append(ev.id),
            consumer="discovery",
        )
        is True
    )
    assert handled_by_discovery == [event.id]


def test_handle_once_rolls_back_processed_marker_when_handler_fails(db_session: Session) -> None:
    _ensure_outbox_tables_for_session(db_session)

    event = Event(
        id=uuid4(),
        type="PostDeleted",
        version=1,
        occurred_at=datetime.now(tz=UTC),
        producer="content",
        data={"postId": "501"},
    )

    def failing_handler(_s: Session, _e: Event) -> None:
        raise RuntimeError("transient handler failure")

    with pytest.raises(RuntimeError, match="transient handler failure"):
        with db_session.begin_nested():
            handle_once(db_session, event, failing_handler, consumer="discovery")

    ran: list[UUID] = []
    assert (
        handle_once(
            db_session,
            event,
            lambda _s, ev: ran.append(ev.id),
            consumer="discovery",
        )
        is True
    )
    assert ran == [event.id]
