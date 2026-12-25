"""Outbox event publishing and idempotent event consumption."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Event:
    """Canonical domain integration event envelope (contract v1)."""

    id: UUID
    type: str
    version: int
    occurred_at: datetime
    producer: str
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to the contract JSON envelope."""
        instant = self.occurred_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return {
            "id": str(self.id),
            "type": self.type,
            "version": self.version,
            "occurredAt": instant,
            "producer": self.producer,
            "data": dict(self.data),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Event:
        """Deserialize from the contract JSON envelope."""
        raw_id = payload["id"]
        event_id = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
        raw_occurred = payload.get("occurredAt", payload.get("occurred_at"))
        if isinstance(raw_occurred, datetime):
            occurred_at = raw_occurred
        elif isinstance(raw_occurred, str):
            normalized = (
                f"{raw_occurred[:-1]}+00:00" if raw_occurred.endswith("Z") else raw_occurred
            )
            occurred_at = datetime.fromisoformat(normalized)
        else:
            raise ValueError("Event payload is missing a valid occurredAt timestamp.")
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=UTC)
        raw_data = payload["data"]
        if not isinstance(raw_data, Mapping):
            raise ValueError("Event data must be a mapping.")
        version = int(payload["version"])
        return cls(
            id=event_id,
            type=str(payload["type"]),
            version=version,
            occurred_at=occurred_at.astimezone(UTC),
            producer=str(payload["producer"]),
            data=dict(raw_data),
        )


Handler = Callable[[Session, Event], None]


class EventBus(Protocol):
    """Subscription interface implemented by in-memory and Redis buses."""

    def subscribe(self, types: set[str], handler: Handler) -> None: ...


_INSERT_OUTBOX = sa.text(
    """
    INSERT INTO outbox (id, type, version, producer, occurred_at, data)
    VALUES (:id, :type, :version, :producer, :occurred_at, :data)
    """
).bindparams(sa.bindparam("data", type_=JSONB))

_INSERT_PROCESSED = sa.text(
    """
    INSERT INTO processed_events (consumer, event_id, processed_at)
    VALUES (:consumer, :event_id, :processed_at)
    ON CONFLICT (consumer, event_id) DO NOTHING
    RETURNING event_id
    """
)


def publish(
    session: Session,
    type: str,
    data: dict[str, Any],
    *,
    producer: str,
    version: int = 1,
) -> Event:
    """Ghi một dòng vào `<schema>.outbox` trong CÙNG transaction của session. Không gửi mạng."""
    if not type.strip():
        raise ValueError("Event type must not be empty.")
    if not producer.strip():
        raise ValueError("Event producer must not be empty.")
    if version < 1:
        raise ValueError("Event version must be >= 1.")

    event = Event(
        id=uuid4(),
        type=type,
        version=version,
        occurred_at=datetime.now(tz=UTC),
        producer=producer,
        data=dict(data),
    )
    session.execute(
        _INSERT_OUTBOX,
        {
            "id": event.id,
            "type": event.type,
            "version": event.version,
            "producer": event.producer,
            "occurred_at": event.occurred_at,
            "data": event.data,
        },
    )
    return event


def accept_projection_event(
    session: Session, event: Event, *, consumer: str, resource: str, deleted: bool
) -> bool:
    """Guard projections with immutable IDs against late delivery after deletion.

    Serialize even when the first message is a delete and no row exists to lock.
    A terminal receipt is kept in the consumer schema in the same transaction
    as deletion. Only IDs survive, never the deleted payload.
    """
    key = f"{consumer}:deleted:{resource}"
    session.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
    )
    if session.scalar(
        sa.text("SELECT 1 FROM processed_events WHERE consumer = :key LIMIT 1"), {"key": key}
    ):
        return False
    if deleted:
        session.execute(
            _INSERT_PROCESSED,
            {"consumer": key, "event_id": event.id, "processed_at": datetime.now(tz=UTC)},
        )
    return True


def handle_once(
    session: Session,
    event: Event,
    handler: Handler,
    *,
    consumer: str = "default",
) -> bool:
    """Bỏ qua nếu `event.id` đã có trong `<schema>.processed_events`; trả True nếu vừa xử lý."""
    if not consumer.strip():
        raise ValueError("Consumer name must not be empty.")

    inserted = session.execute(
        _INSERT_PROCESSED,
        {
            "consumer": consumer,
            "event_id": event.id,
            "processed_at": datetime.now(tz=UTC),
        },
    ).scalar_one_or_none()
    if inserted is None:
        return False

    handler(session, event)
    return True
