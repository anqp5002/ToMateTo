"""Event stream transport abstraction with in-memory and Redis Streams backends."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol, cast

import redis

from tomateto.service_kit.events import Event

DEFAULT_REDIS_URL: Final = "redis://127.0.0.1:56379/0"
DEFAULT_STREAM_PREFIX: Final = "tomateto:events:"


def stream_name_for(event_type: str, prefix: str = DEFAULT_STREAM_PREFIX) -> str:
    """Return the stream key for `event_type` (one stream per event type)."""
    return f"{prefix}{event_type}"


@dataclass(frozen=True, slots=True)
class StreamMessage:
    """A single event message read from a stream consumer group."""

    stream: str
    message_id: str
    event: Event


class StreamTransport(Protocol):
    """Transport contract shared by `OutboxRelay` and `ConsumerRunner`."""

    def publish(self, event: Event) -> str: ...

    def read_group(
        self,
        event_types: set[str] | Sequence[str],
        *,
        group: str,
        consumer: str,
        count: int = 50,
        block_ms: int = 0,
    ) -> list[StreamMessage]: ...

    def ack(self, stream: str, group: str, message_id: str) -> None: ...


class InMemoryStreamTransport:
    """In-memory stream transport for fast deterministic unit tests."""

    def __init__(self, *, stream_prefix: str = DEFAULT_STREAM_PREFIX) -> None:
        self._prefix = stream_prefix
        self._streams: dict[str, list[tuple[str, Event]]] = {}
        self._cursors: dict[tuple[str, str], int] = {}
        self._pending: dict[tuple[str, str], set[str]] = {}
        self._seq = 0

    def publish(self, event: Event) -> str:
        stream = stream_name_for(event.type, self._prefix)
        self._seq += 1
        message_id = f"{self._seq}-0"
        self._streams.setdefault(stream, []).append((message_id, event))
        return message_id

    def read_group(
        self,
        event_types: set[str] | Sequence[str],
        *,
        group: str,
        consumer: str,
        count: int = 50,
        block_ms: int = 0,
    ) -> list[StreamMessage]:
        del consumer, block_ms
        if count <= 0 or not event_types:
            return []
        collected: list[StreamMessage] = []
        for event_type in sorted(set(event_types)):
            if len(collected) >= count:
                break
            stream = stream_name_for(event_type, self._prefix)
            entries = self._streams.get(stream, [])
            cursor = self._cursors.get((stream, group), 0)
            remaining = count - len(collected)
            batch = entries[cursor : cursor + remaining]
            if not batch:
                continue
            self._cursors[(stream, group)] = cursor + len(batch)
            pending = self._pending.setdefault((stream, group), set())
            for message_id, event in batch:
                pending.add(message_id)
                collected.append(StreamMessage(stream=stream, message_id=message_id, event=event))
        return collected

    def ack(self, stream: str, group: str, message_id: str) -> None:
        pending = self._pending.get((stream, group))
        if pending is not None:
            pending.discard(message_id)

    def messages_for(self, event_type: str) -> list[Event]:
        """Test helper returning all published events for `event_type`."""
        stream = stream_name_for(event_type, self._prefix)
        return [event for _, event in self._streams.get(stream, ())]

    def pending_ids(self, event_type: str, group: str) -> set[str]:
        """Test helper returning unacknowledged message IDs for `(event_type, group)`."""
        stream = stream_name_for(event_type, self._prefix)
        return set(self._pending.get((stream, group), set()))


class _Closable(Protocol):
    def close(self) -> None: ...


class RedisStreamTransport:
    """Redis Streams transport using `XADD`, `XGROUP CREATE`, `XREADGROUP`, and `XACK`."""

    def __init__(
        self,
        redis_url: str | None = None,
        *,
        client: redis.Redis | None = None,
        stream_prefix: str = DEFAULT_STREAM_PREFIX,
    ) -> None:
        resolved_url = redis_url or os.environ.get("REDIS_URL") or DEFAULT_REDIS_URL
        self._client = (
            client
            if client is not None
            else redis.Redis.from_url(resolved_url, decode_responses=True)
        )
        self._prefix = stream_prefix
        self._known_groups: set[tuple[str, str]] = set()

    @property
    def client(self) -> redis.Redis:
        return self._client

    def close(self) -> None:
        cast(_Closable, self._client).close()

    def publish(self, event: Event) -> str:
        stream = stream_name_for(event.type, self._prefix)
        payload = json.dumps(event.to_dict(), separators=(",", ":"))
        raw_id = self._client.xadd(stream, {"payload": payload})
        return _decode_text(raw_id)

    def ensure_group(self, stream: str, group: str) -> None:
        key = (stream, group)
        if key in self._known_groups:
            return
        try:
            self._client.xgroup_create(stream, group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        self._known_groups.add(key)

    def read_group(
        self,
        event_types: set[str] | Sequence[str],
        *,
        group: str,
        consumer: str,
        count: int = 50,
        block_ms: int = 0,
    ) -> list[StreamMessage]:
        if count <= 0 or not event_types:
            return []
        streams: dict[str | bytes | memoryview, int | str | bytes | memoryview] = {}
        for event_type in sorted(set(event_types)):
            stream = stream_name_for(event_type, self._prefix)
            self.ensure_group(stream, group)
            streams[stream] = ">"

        try:
            raw_batches = self._client.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams=streams,
                count=count,
                block=block_ms if block_ms > 0 else None,
            )
        except redis.ResponseError as exc:
            if "NOGROUP" not in str(exc):
                raise
            self._known_groups.clear()
            for stream_key in streams:
                self.ensure_group(_decode_text(stream_key), group)
            raw_batches = self._client.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams=streams,
                count=count,
                block=block_ms if block_ms > 0 else None,
            )

        return _parse_xreadgroup(raw_batches)

    def ack(self, stream: str, group: str, message_id: str) -> None:
        self._client.xack(stream, group, message_id)


def _decode_text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _parse_xreadgroup(raw_batches: object) -> list[StreamMessage]:
    if not isinstance(raw_batches, list):
        return []
    messages: list[StreamMessage] = []
    for stream_entry in raw_batches:
        if not isinstance(stream_entry, list | tuple) or len(stream_entry) != 2:
            continue
        stream_name = _decode_text(stream_entry[0])
        records = stream_entry[1]
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, list | tuple) or len(record) != 2:
                continue
            message_id = _decode_text(record[0])
            fields = record[1]
            if not isinstance(fields, dict):
                continue
            raw_payload = fields.get("payload")
            if raw_payload is None:
                raw_payload = fields.get(b"payload")
            if raw_payload is None:
                continue
            parsed = json.loads(_decode_text(raw_payload))
            if not isinstance(parsed, dict):
                continue
            messages.append(
                StreamMessage(
                    stream=stream_name,
                    message_id=message_id,
                    event=Event.from_dict(parsed),
                )
            )
    return messages
