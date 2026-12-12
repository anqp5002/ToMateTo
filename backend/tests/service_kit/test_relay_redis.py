"""Live Redis Streams + PostgreSQL outbox relay and consumer runner tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Protocol, cast
from uuid import UUID, uuid4

import pytest
import redis
from alembic import command
from db.connection import make_engine, s8_test_database_url
from db.testing import _alembic_config
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url

from tests.conftest import ensure_database, resolve_test_database_url
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.db import session_factory as make_session_factory
from tomateto.service_kit.events import Event, publish
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import DEFAULT_REDIS_URL, RedisStreamTransport, stream_name_for

pytestmark = pytest.mark.redis


def _alembic_test_url() -> str:
    raw = resolve_test_database_url()
    parsed = make_url(raw)
    name = parsed.database or ""
    if name.endswith("_test"):
        return s8_test_database_url()
    alembic_name = name if name.endswith("_s8_test") else f"{name}_s8_test"
    return parsed.set(database=alembic_name).render_as_string(hide_password=False)


@pytest.fixture(scope="module")
def relay_pg_engine() -> Iterator[Engine]:
    url = _alembic_test_url()
    ensure_database(url)
    command.upgrade(_alembic_config(url), "head")
    engine = make_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


class _Closable(Protocol):
    def close(self) -> None: ...


def _close_redis(client: redis.Redis) -> None:
    cast(_Closable, client).close()


def _redis_client_or_skip() -> redis.Redis:
    url = os.environ.get("REDIS_URL") or DEFAULT_REDIS_URL
    client = redis.Redis.from_url(url, decode_responses=True)
    try:
        client.ping()
    except redis.RedisError as exc:
        _close_redis(client)
        pytest.skip(f"Redis unavailable at {url}: {exc}")
    return client


def test_live_outbox_relay_and_consumer_runner_redis_idempotent(relay_pg_engine: Engine) -> None:
    redis_client = _redis_client_or_skip()
    factory = make_session_factory(relay_pg_engine)
    prefix = f"tomateto:test:{uuid4().hex}:events:"
    transport = RedisStreamTransport(client=redis_client, stream_prefix=prefix)
    noti_consumer = f"notification-{uuid4().hex[:8]}"
    disc_consumer = f"discovery-{uuid4().hex[:8]}"
    created_ids: list[UUID] = []

    try:
        # 1. Insert 3 outbox rows in a real PostgreSQL transaction.
        with factory() as session:
            for idx in range(1, 4):
                ev = publish(
                    session,
                    "PostLiked",
                    {"postId": str(500 + idx), "likerId": "30", "authorId": "12", "liked": True},
                    producer="social",
                )
                created_ids.append(ev.id)
            session.commit()

        # 2. Relay once -> 3 events pushed to Redis stream & marked published_at.
        relay = OutboxRelay(factory, transport)
        assert relay.run_once() == 3

        with factory() as session:
            unpublished_count = session.execute(
                text("SELECT COUNT(*) FROM outbox WHERE id = ANY(:ids) AND published_at IS NULL"),
                {"ids": created_ids},
            ).scalar_one()
            assert unpublished_count == 0

        # 3. Run relay a second time -> 0 events relayed.
        assert relay.run_once() == 0

        # 4. Consumer processes the 3 events from Redis Streams via handle_once.
        noti_received: list[Event] = []
        noti_runner = ConsumerRunner(
            consumer=noti_consumer,
            session_factory=factory,
            transport=transport,
        )
        noti_runner.subscribe({"PostLiked"}, lambda _s, ev: noti_received.append(ev))
        assert noti_runner.run_once() == 3
        assert {ev.id for ev in noti_received} == set(created_ids)
        assert len(noti_received) == 3

        # 5. Re-delivering a duplicate event on the stream is idempotent (still 3).
        transport.publish(noti_received[0])
        assert noti_runner.run_once() == 0
        assert len(noti_received) == 3

        # 6. A separate consumer group independently receives the 3 events.
        disc_received: list[UUID] = []
        disc_runner = ConsumerRunner(
            consumer=disc_consumer,
            session_factory=factory,
            transport=transport,
        )
        disc_runner.subscribe({"PostLiked"}, lambda _s, ev: disc_received.append(ev.id))
        assert disc_runner.run_once() == 3
        assert set(disc_received) == set(created_ids)
        assert len(disc_received) == 3
    finally:
        redis_client.delete(stream_name_for("PostLiked", prefix))
        _close_redis(redis_client)
        with factory() as cleanup_session:
            if created_ids:
                cleanup_session.execute(
                    text("DELETE FROM outbox WHERE id = ANY(:ids)"),
                    {"ids": created_ids},
                )
            cleanup_session.execute(
                text("DELETE FROM processed_events WHERE consumer = ANY(:consumers)"),
                {"consumers": [noti_consumer, disc_consumer]},
            )
            cleanup_session.commit()
