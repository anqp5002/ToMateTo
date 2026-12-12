"""Two-way block list cache (`blocks:{userId}`) supporting in-memory and Redis backends."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from threading import Lock
from typing import Protocol, cast

from redis import Redis
from redis.exceptions import RedisError


class BlockCache(Protocol):
    """Cache contract for two-way excluded user IDs keyed by `user_id`."""

    def get(self, user_id: int) -> list[int] | None: ...

    def set(self, user_id: int, excluded_user_ids: Sequence[int]) -> None: ...

    def invalidate(self, user_id: int) -> None: ...

    def invalidate_pair(self, blocker_id: int, blocked_id: int) -> None: ...


class InMemoryBlockCache:
    """Thread-safe in-memory `BlockCache` for local execution and tests."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._entries: dict[int, tuple[int, ...]] = {}

    def get(self, user_id: int) -> list[int] | None:
        with self._lock:
            hit = self._entries.get(user_id)
            return list(hit) if hit is not None else None

    def set(self, user_id: int, excluded_user_ids: Sequence[int]) -> None:
        normalized = tuple(sorted({int(uid) for uid in excluded_user_ids}))
        with self._lock:
            self._entries[user_id] = normalized

    def invalidate(self, user_id: int) -> None:
        with self._lock:
            self._entries.pop(user_id, None)

    def invalidate_pair(self, blocker_id: int, blocked_id: int) -> None:
        with self._lock:
            self._entries.pop(blocker_id, None)
            self._entries.pop(blocked_id, None)


class RedisBlockCache:
    """Redis-backed `BlockCache` storing sorted JSON user IDs under `blocks:{userId}`."""

    def __init__(
        self,
        client: Redis,
        *,
        ttl_s: int = 300,
        key_prefix: str = "blocks:",
    ) -> None:
        self._client = client
        self._ttl_s = ttl_s
        self._key_prefix = key_prefix

    @classmethod
    def from_url(
        cls,
        redis_url: str,
        *,
        ttl_s: int = 300,
        key_prefix: str = "blocks:",
    ) -> RedisBlockCache:
        client = Redis.from_url(redis_url, decode_responses=True)
        return cls(client, ttl_s=ttl_s, key_prefix=key_prefix)

    def _key(self, user_id: int) -> str:
        return f"{self._key_prefix}{user_id}"

    def get(self, user_id: int) -> list[int] | None:
        try:
            raw = cast(str | bytes | bytearray | None, self._client.get(self._key(user_id)))
        except RedisError:
            return None
        if raw is None:
            return None
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return None
        if not isinstance(parsed, list):
            return None
        return [int(item) for item in parsed]

    def set(self, user_id: int, excluded_user_ids: Sequence[int]) -> None:
        normalized = sorted({int(uid) for uid in excluded_user_ids})
        try:
            self._client.set(self._key(user_id), json.dumps(normalized), ex=self._ttl_s)
        except RedisError:
            return

    def invalidate(self, user_id: int) -> None:
        try:
            self._client.delete(self._key(user_id))
        except RedisError:
            return

    def invalidate_pair(self, blocker_id: int, blocked_id: int) -> None:
        try:
            self._client.delete(self._key(blocker_id), self._key(blocked_id))
        except RedisError:
            return


def build_block_cache(redis_url: str | None = None) -> BlockCache:
    """Build `RedisBlockCache` when `REDIS_URL` is configured, else `InMemoryBlockCache`."""
    resolved_url = redis_url if redis_url is not None else os.environ.get("REDIS_URL")
    if resolved_url and resolved_url.strip():
        return RedisBlockCache.from_url(resolved_url.strip())
    return InMemoryBlockCache()
