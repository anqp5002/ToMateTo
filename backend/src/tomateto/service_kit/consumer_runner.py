"""Stream consumer runner dispatching events through `handle_once`."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event as ThreadEvent

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, Handler, handle_once
from tomateto.service_kit.flow_trace import trace_step
from tomateto.service_kit.stream import StreamMessage, StreamTransport


class ConsumerRunner(EventBus):
    """Read messages from `StreamTransport` and invoke handlers via `handle_once`."""

    def __init__(
        self,
        *,
        consumer: str,
        session_factory: Callable[[], Session],
        transport: StreamTransport,
        group: str | None = None,
        consumer_name: str | None = None,
        batch_size: int = 50,
        block_ms: int = 0,
    ) -> None:
        if not consumer.strip():
            raise ValueError("consumer must not be empty.")
        if batch_size <= 0:
            raise ValueError("batch_size must be positive.")
        self._consumer = consumer
        self._session_factory = session_factory
        self._transport = transport
        self._group = group or consumer
        self._consumer_name = consumer_name or f"{consumer}-1"
        self._batch_size = batch_size
        self._block_ms = block_ms
        self._handlers: dict[str, list[Handler]] = {}

    @property
    def consumer(self) -> str:
        """Key already used by the runner for idempotent event delivery."""
        return self._consumer

    def subscribe(self, types: set[str], handler: Handler) -> None:
        """Register `handler` for each event type in `types`."""
        for event_type in types:
            self._handlers.setdefault(event_type, []).append(handler)

    def run_once(self) -> int:
        """Poll one batch of messages and process each through `handle_once`."""
        if not self._handlers:
            return 0
        messages = self._transport.read_group(
            set(self._handlers),
            group=self._group,
            consumer=self._consumer_name,
            count=self._batch_size,
            block_ms=self._block_ms,
        )
        processed = 0
        for msg in messages:
            if self._handle_message(msg):
                processed += 1
        return processed

    def _handle_message(self, msg: StreamMessage) -> bool:
        handlers = self._handlers.get(msg.event.type, ())
        if not handlers:
            self._transport.ack(msg.stream, self._group, msg.message_id)
            return False

        def combined(session: Session, event: Event) -> None:
            for fn in handlers:
                fn(session, event)

        session = self._session_factory()
        try:
            did_process = handle_once(
                session,
                msg.event,
                combined,
                consumer=self._consumer,
            )
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

        self._transport.ack(msg.stream, self._group, msg.message_id)
        if did_process:
            trace_step(f"{self._group}.acked", event_id=msg.event.id, stream_id=msg.message_id)
        return did_process

    def run_forever(
        self,
        *,
        poll_interval_s: float = 0.2,
        stop_event: ThreadEvent | None = None,
    ) -> None:
        """Continuously poll stream messages until `stop_event` is set."""
        stopper = stop_event or ThreadEvent()
        while not stopper.is_set():
            processed = self.run_once()
            if processed == 0 and self._block_ms == 0:
                stopper.wait(poll_interval_s)
