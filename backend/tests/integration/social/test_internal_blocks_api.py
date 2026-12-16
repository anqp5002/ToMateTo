"""Integration tests for `GET /internal/blocks/{user_id}` and `BlockCache` invalidation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

from db.testing import engine, session  # noqa: F401
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy.orm import Session

from tests.integration.social._helpers import sync_sequences
from tests.support.factories import insert_block, insert_user
from tomateto.service_kit.events import Event
from tomateto.service_kit.principal import TEST_KEY, sign_for_test
from tomateto.service_kit.testing import InMemoryBus
from tomateto.services.social.business.block_cache import InMemoryBlockCache, RedisBlockCache
from tomateto.services.social.consumers.block_events import register_block_consumers
from tomateto.services.social.internal_api import router as social_internal_router


def _make_test_app(db_session: Session, cache: InMemoryBlockCache) -> FastAPI:
    app = FastAPI()
    app.include_router(social_internal_router)

    def _session_factory() -> Session:
        return Session(
            bind=db_session.connection(),
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

    app.state.internal_principal_key = TEST_KEY
    app.state.social_session_factory = _session_factory
    app.state.social_block_cache = cache
    return app


def test_internal_blocks_requires_valid_principal_and_caches_with_invalidation(
    session: Session,  # noqa: F811
) -> None:
    """Verify 401 auth check, 200 two-way blocks, cache hit, and `UserBlocked` invalidation."""
    sync_sequences(session)
    conn = session.connection()
    viewer = insert_user(conn)
    outgoing = insert_user(conn)
    incoming = insert_user(conn)
    later_blocked = insert_user(conn)
    insert_block(conn, blocker_id=viewer, blocked_id=outgoing)
    insert_block(conn, blocker_id=incoming, blocked_id=viewer)
    session.flush()

    cache = InMemoryBlockCache()
    app = _make_test_app(session, cache)
    bus = InMemoryBus()
    register_block_consumers(bus, cache)

    with TestClient(app) as client:
        # Missing or invalid x-principal -> 401 UNAUTHENTICATED
        missing = client.get(f"/internal/blocks/{viewer}")
        assert missing.status_code == 401
        assert missing.json() == {"code": "UNAUTHENTICATED"}

        bad = client.get(f"/internal/blocks/{viewer}", headers={"x-principal": "invalid.signature"})
        assert bad.status_code == 401
        assert bad.json() == {"code": "UNAUTHENTICATED"}

        # Valid x-principal -> 200 sorted string IDs (two-way)
        headers = {"x-principal": sign_for_test(viewer)}
        ok = client.get(f"/internal/blocks/{viewer}", headers=headers)
        assert ok.status_code == 200
        expected = [str(uid) for uid in sorted([outgoing, incoming])]
        assert ok.json() == {"excludedUserIds": expected}
        assert cache.get(viewer) == sorted([outgoing, incoming])

        # New block added in DB while cache is warm -> cache still returns old list
        insert_block(conn, blocker_id=later_blocked, blocked_id=viewer)
        session.flush()
        warm = client.get(f"/internal/blocks/{viewer}", headers=headers)
        assert warm.status_code == 200
        assert warm.json() == {"excludedUserIds": expected}

        # UserBlocked event invalidates cache for both blocker and blocked
        evt = Event(
            id=uuid4(),
            type="UserBlocked",
            version=1,
            occurred_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
            producer="social",
            data={"blockerId": str(later_blocked), "blockedId": str(viewer), "blocked": True},
        )
        bus.deliver(session, evt)
        assert cache.get(viewer) is None
        assert cache.get(later_blocked) is None

        # Next request hits DB and populates updated cache
        refreshed = client.get(f"/internal/blocks/{viewer}", headers=headers)
        assert refreshed.status_code == 200
        assert refreshed.json() == {
            "excludedUserIds": [str(uid) for uid in sorted([outgoing, incoming, later_blocked])]
        }


def test_redis_block_cache_round_trip_with_fake_client() -> None:
    """`RedisBlockCache` stores JSON under `blocks:{userId}` and invalidates pairs."""

    class _FakeRedis:
        def __init__(self) -> None:
            self.store: dict[str, str] = {}

        def get(self, key: str) -> str | None:
            return self.store.get(key)

        def set(self, key: str, value: str, *, ex: int | None = None) -> None:
            _ = ex
            self.store[key] = value

        def delete(self, *keys: str) -> None:
            for key in keys:
                self.store.pop(key, None)

    fake_redis = _FakeRedis()
    cache = RedisBlockCache(cast(Redis, fake_redis))
    assert cache.get(12) is None

    cache.set(12, [41, 30, 30])
    assert fake_redis.store["blocks:12"] == "[30, 41]"
    assert cache.get(12) == [30, 41]

    cache.set(30, [12])
    cache.invalidate_pair(12, 30)
    assert cache.get(12) is None
    assert cache.get(30) is None
