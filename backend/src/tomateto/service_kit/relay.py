"""Outbox relay polling unpublished rows from `outbox` to `StreamTransport`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from threading import Event as ThreadEvent
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.events import Event
from tomateto.service_kit.flow_trace import trace_step
from tomateto.service_kit.stream import StreamTransport

_SELECT_UNPUBLISHED = sa.text(
    """
    SELECT id, type, version, producer, occurred_at, data
    FROM outbox
    WHERE published_at IS NULL
    ORDER BY occurred_at, id
    LIMIT :limit
    FOR UPDATE SKIP LOCKED
    """
)

_MARK_PUBLISHED = sa.text(
    """
    UPDATE outbox
    SET published_at = :published_at
    WHERE id = :id AND published_at IS NULL
    """
)


class OutboxRelay:
    """Poll `outbox` rows where `published_at IS NULL`, publish, and mark published."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        transport: StreamTransport,
        *,
        batch_size: int = 100,
        clock: Clock | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive.")
        self._session_factory = session_factory
        self._transport = transport
        self._batch_size = batch_size
        self._clock = clock or Clock()

    def run_once(self) -> int:
        """Relay up to `batch_size` unpublished outbox rows in a single transaction."""
        session = self._session_factory()
        try:
            relayed = self.relay_session(session)
            session.commit()
            return relayed
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def relay_session(self, session: Session) -> int:
        """Relay unpublished rows using the caller's open `Session` transaction."""
        rows = session.execute(_SELECT_UNPUBLISHED, {"limit": self._batch_size}).mappings().all()
        if not rows:
            return 0

        published_count = 0
        for row in rows:
            event = _row_to_event(row)
            stream_id = self._transport.publish(event)
            trace_step("relay.published", event_id=event.id, stream_id=stream_id)
            session.execute(
                _MARK_PUBLISHED,
                {"id": event.id, "published_at": self._clock.now()},
            )
            published_count += 1
        return published_count

    def run_forever(
        self,
        *,
        poll_interval_s: float = 0.5,
        stop_event: ThreadEvent | None = None,
    ) -> None:
        """Continuously relay outbox rows until `stop_event` is set."""
        stopper = stop_event or ThreadEvent()
        while not stopper.is_set():
            relayed = self.run_once()
            if relayed == 0:
                stopper.wait(poll_interval_s)


def _row_to_event(row: Any) -> Event:
    raw_occurred = row["occurred_at"]
    if isinstance(raw_occurred, datetime):
        occurred_at = raw_occurred if raw_occurred.tzinfo else raw_occurred.replace(tzinfo=UTC)
    else:
        occurred_at = datetime.fromisoformat(str(raw_occurred))
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=UTC)
    raw_id = row["id"]
    event_id = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
    return Event(
        id=event_id,
        type=str(row["type"]),
        version=int(row["version"]),
        occurred_at=occurred_at.astimezone(UTC),
        producer=str(row["producer"]),
        data=dict(row["data"]),
    )
