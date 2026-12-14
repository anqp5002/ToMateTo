"""Transactional outbox and consumer deduplication."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Identity,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Session
from sqlalchemy.types import Uuid

PRODUCERS = frozenset({"identity", "content", "social", "notification", "discovery"})
CONTRACTS = Path(__file__).resolve().parents[4] / "contracts"
_EVENT_TYPE = re.compile(r"[A-Z][A-Za-z0-9]{0,79}")


@dataclass(frozen=True)
class Event:
    id: UUID
    type: str
    version: int
    occurred_at: datetime
    producer: str
    data: dict[str, Any]

    def to_payload(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "type": self.type,
            "version": self.version,
            "occurredAt": self.occurred_at.isoformat(),
            "producer": self.producer,
            "data": self.data,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "Event":
        event_type, version = payload["type"], payload["version"]
        producer, data = payload["producer"], payload["data"]
        if (
            not isinstance(event_type, str)
            or not _EVENT_TYPE.fullmatch(event_type)
            or type(version) is not int
            or version < 1
            or not isinstance(producer, str)
            or producer not in PRODUCERS
            or not isinstance(data, dict)
        ):
            raise ValueError("Invalid event envelope.")
        occurred_at = datetime.fromisoformat(payload["occurredAt"])
        if occurred_at.utcoffset() is None:
            raise ValueError("Event timestamps require a time zone.")
        return cls(UUID(payload["id"]), event_type, version, occurred_at, producer, data)


@cache
def event_tables(schema: str = "public") -> tuple[Table, Table]:
    if schema != "public" and schema not in PRODUCERS:
        raise ValueError("Unknown event schema.")
    metadata = MetaData(schema=schema)
    outbox = Table(
        "outbox",
        metadata,
        Column("sequence", BigInteger, Identity(), primary_key=True),
        Column("id", Uuid, nullable=False, unique=True),
        Column("type", String(80), nullable=False),
        Column("version", Integer, nullable=False),
        Column("occurred_at", DateTime(timezone=True), nullable=False),
        Column("producer", String(24), nullable=False),
        Column("data", JSONB, nullable=False),
        Column("published_at", DateTime(timezone=True)),
    )
    processed = Table(
        "processed_events",
        metadata,
        Column("event_id", Uuid, primary_key=True),
        Column("consumer", Text, primary_key=True),
        Column("processed_at", DateTime(timezone=True), nullable=False),
    )
    return outbox, processed


def publish(
    session: Session,
    type: str,
    data: dict[str, Any],
    *,
    producer: str,
    version: int = 1,
) -> Event:
    """Insert in the producer transaction. The caller owns commit and rollback."""
    if producer not in PRODUCERS or not _EVENT_TYPE.fullmatch(type) or version < 1:
        raise ValueError("Invalid outbox event.")
    event = Event(uuid4(), type, version, datetime.now(UTC), producer, data)
    outbox, _ = event_tables()
    session.execute(
        outbox.insert().values(
            id=event.id,
            type=event.type,
            version=event.version,
            occurred_at=event.occurred_at,
            producer=event.producer,
            data=event.data,
        )
    )
    return event


Handler = Callable[[Session, Event], None]


class EventBus(Protocol):
    def subscribe(self, types: set[str], handler: Handler) -> None: ...


class InMemoryBus:
    """Deliver events synchronously to subscribers during tests."""

    def __init__(self) -> None:
        self._subscriptions: list[tuple[frozenset[str], Handler]] = []

    def subscribe(self, types: set[str], handler: Handler) -> None:
        self._subscriptions.append((frozenset(types), handler))

    def deliver(self, session: Session, event: Event) -> None:
        for types, handler in self._subscriptions:
            if event.type in types:
                handler(session, event)

    @staticmethod
    def load_sample(type: str) -> Event:
        if not _EVENT_TYPE.fullmatch(type):
            raise ValueError("Invalid event type.")
        path = CONTRACTS / "events" / f"{type}.v1.json"
        return Event.from_payload(json.loads(path.read_text(encoding="utf-8")))


def _consumer_name(handler: Handler) -> str:
    name = getattr(handler, "consumer_name", None)
    if name is not None:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A nonempty consumer name is required.")
        return name
    target = handler if hasattr(handler, "__qualname__") else type(handler)
    return f"{target.__module__}.{target.__qualname__}"


def handle_once(session: Session, event: Event, handler: Handler) -> bool:
    """Deduplicate each consumer in the caller's transaction before it ACKs."""
    _, processed = event_tables()
    with session.begin_nested():
        claimed = session.scalar(
            insert(processed)
            .values(
                event_id=event.id, consumer=_consumer_name(handler), processed_at=datetime.now(UTC)
            )
            .on_conflict_do_nothing(index_elements=[processed.c.event_id, processed.c.consumer])
            .returning(processed.c.event_id)
        )
        if claimed is None:
            return False
        handler(session, event)
    return True
