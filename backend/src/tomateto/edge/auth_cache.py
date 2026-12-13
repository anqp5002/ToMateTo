"""Edge auth cache for `revoked_tokens`, `token_version`, and verified bearer tokens."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC
from enum import Enum
from threading import Lock
from typing import Any, Final, Protocol, cast
from uuid import UUID

import jwt
from redis import Redis
from redis.exceptions import RedisError

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.principal import Principal

REVOKED_PREFIX: Final[str] = "auth:revoked:"
TOKEN_VERSION_PREFIX: Final[str] = "auth:token_version:"  # noqa: S105
INACTIVE_PREFIX: Final[str] = "auth:inactive:"
TOKEN_PREFIX: Final[str] = "auth:token:"  # noqa: S105

DEFAULT_TOKEN_TTL_S: Final[int] = 300
DEFAULT_VERSION_TTL_S: Final[int] = 7 * 24 * 60 * 60
_MAX_BIGINT: Final[int] = 9_223_372_036_854_775_807
_EXPECTED_JWT_LIFETIME_S: Final[int] = 7 * 24 * 60 * 60


class CacheStatus(str, Enum):
    """Outcome of looking up a bearer token in Edge auth cache."""

    HIT = "HIT"
    MISS = "MISS"
    INVALID = "INVALID"


@dataclass(frozen=True, slots=True)
class CacheLookupResult:
    """Result of an Edge auth cache lookup."""

    status: CacheStatus
    principal: Principal | None = None


class RedisClientProtocol(Protocol):
    """Minimal synchronous Redis client subset used by `RedisEdgeAuthCache`."""

    def get(self, name: str) -> Any: ...

    def set(self, name: str, value: str, *, ex: int | None = None) -> Any: ...

    def delete(self, *names: str) -> Any: ...


class EdgeAuthCache(Protocol):
    """Contract for Edge bearer token, revocation, and `token_version` caching."""

    def lookup_token(
        self,
        raw_token: str,
        *,
        jwt_secret: str | None = None,
    ) -> CacheLookupResult: ...

    def store_verified(
        self,
        raw_token: str,
        principal: Principal,
        *,
        token_ttl_s: int = DEFAULT_TOKEN_TTL_S,
        version_ttl_s: int = DEFAULT_VERSION_TTL_S,
    ) -> None: ...

    def is_revoked(self, jti: UUID | str) -> bool: ...

    def get_token_version(self, user_id: int) -> int | None: ...

    def is_inactive(self, user_id: int) -> bool: ...


def _token_digest(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _parse_jwt_locally(raw_token: str, jwt_secret: str, now_ts: int) -> Principal | None:
    try:
        if len(raw_token.encode("utf-8")) >= 1024:
            return None
        payload = jwt.decode(
            raw_token,
            jwt_secret,
            algorithms=["HS256"],
            options={
                "require": ["sub", "jti", "ver", "iat", "exp"],
                "verify_exp": False,
                "verify_iat": False,
                "verify_nbf": False,
            },
        )
        if set(payload) != {"sub", "jti", "ver", "iat", "exp"}:
            return None
        sub = payload["sub"]
        jti_raw = payload["jti"]
        ver = payload["ver"]
        iat = payload["iat"]
        exp = payload["exp"]
        if not isinstance(sub, str) or re.fullmatch(r"[1-9][0-9]*", sub) is None:
            return None
        user_id = int(sub)
        if user_id > _MAX_BIGINT:
            return None
        if not isinstance(jti_raw, str):
            return None
        jti = UUID(jti_raw)
        if jti.version != 4 or str(jti) != jti_raw:
            return None
        if type(ver) is not int or ver < 0 or type(iat) is not int or type(exp) is not int:
            return None
        if iat > now_ts or exp <= now_ts or exp - iat != _EXPECTED_JWT_LIFETIME_S:
            return None
        return Principal(user_id=user_id, jti=jti, version=ver)
    except (jwt.InvalidTokenError, ValueError, OverflowError, OSError):
        return None


def _extract_unverified_exp(raw_token: str) -> int | None:
    try:
        payload = jwt.decode(
            raw_token,
            options={"verify_signature": False, "verify_exp": False},
            algorithms=["HS256"],
        )
    except (jwt.InvalidTokenError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    return exp if type(exp) is int else None


def _parse_cached_principal(raw_json: str) -> Principal | None:
    try:
        data = json.loads(raw_json)
        if not isinstance(data, dict):
            return None
        user_id = int(data["userId"])
        jti = UUID(str(data["jti"]))
        version = int(data["version"])
        if user_id <= 0 or version < 0:
            return None
        return Principal(user_id=user_id, jti=jti, version=version)
    except (ValueError, TypeError, KeyError):
        return None


class _BaseEdgeAuthCache:
    """Shared lookup/store algorithm parameterized over key-value get/set operations."""

    def __init__(self, *, clock: Clock | None = None) -> None:
        self._clock = clock or Clock()

    def _kv_get(self, key: str) -> str | None:
        raise NotImplementedError

    def _kv_set(self, key: str, value: str, *, ex: int) -> None:
        raise NotImplementedError

    def is_revoked(self, jti: UUID | str) -> bool:
        """Return `True` if `jti` is marked revoked in cache."""
        return self._kv_get(f"{REVOKED_PREFIX}{jti}") is not None

    def get_token_version(self, user_id: int) -> int | None:
        """Return cached `token_version` for `user_id`, or `None` on miss."""
        raw = self._kv_get(f"{TOKEN_VERSION_PREFIX}{user_id}")
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def is_inactive(self, user_id: int) -> bool:
        """Return `True` if `user_id` is marked deactivated in cache."""
        return self._kv_get(f"{INACTIVE_PREFIX}{user_id}") is not None

    def lookup_token(
        self,
        raw_token: str,
        *,
        jwt_secret: str | None = None,
    ) -> CacheLookupResult:
        """Check token against local JWT policy (if secret provided), revocations, and version."""
        now_ts = int(self._clock.now().astimezone(UTC).timestamp())
        principal: Principal | None
        if jwt_secret is not None:
            principal = _parse_jwt_locally(raw_token, jwt_secret, now_ts)
            if principal is None:
                return CacheLookupResult(CacheStatus.INVALID)
        else:
            cached = self._kv_get(f"{TOKEN_PREFIX}{_token_digest(raw_token)}")
            if cached is None:
                return CacheLookupResult(CacheStatus.MISS)
            principal = _parse_cached_principal(cached)
            if principal is None:
                return CacheLookupResult(CacheStatus.MISS)

        if self.is_revoked(principal.jti) or self.is_inactive(principal.user_id):
            return CacheLookupResult(CacheStatus.INVALID)

        cached_version = self.get_token_version(principal.user_id)
        if cached_version is None:
            return CacheLookupResult(CacheStatus.MISS)
        if cached_version != principal.version:
            return CacheLookupResult(CacheStatus.INVALID)
        return CacheLookupResult(CacheStatus.HIT, principal=principal)

    def store_verified(
        self,
        raw_token: str,
        principal: Principal,
        *,
        token_ttl_s: int = DEFAULT_TOKEN_TTL_S,
        version_ttl_s: int = DEFAULT_VERSION_TTL_S,
    ) -> None:
        """Cache a verified token and its `token_version` for subsequent Edge requests."""
        effective_ttl = token_ttl_s
        exp = _extract_unverified_exp(raw_token)
        if exp is not None:
            now_ts = int(self._clock.now().astimezone(UTC).timestamp())
            remaining = exp - now_ts
            if remaining <= 0:
                return
            effective_ttl = min(effective_ttl, remaining)
        if effective_ttl > 0:
            payload = json.dumps(
                {
                    "userId": str(principal.user_id),
                    "jti": str(principal.jti),
                    "version": principal.version,
                },
                separators=(",", ":"),
            )
            self._kv_set(f"{TOKEN_PREFIX}{_token_digest(raw_token)}", payload, ex=effective_ttl)
        if version_ttl_s > 0:
            self._kv_set(
                f"{TOKEN_VERSION_PREFIX}{principal.user_id}",
                str(principal.version),
                ex=version_ttl_s,
            )


class InMemoryEdgeAuthCache(_BaseEdgeAuthCache):
    """Thread-safe in-memory `EdgeAuthCache` for local execution and tests."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        backing_store: dict[str, tuple[str, float | None]] | None = None,
        lock: Lock | None = None,
    ) -> None:
        super().__init__(clock=clock)
        self._store = backing_store if backing_store is not None else {}
        self._lock = lock or Lock()

    def _now_ts(self) -> float:
        return self._clock.now().astimezone(UTC).timestamp()

    def _kv_get(self, key: str) -> str | None:
        now_ts = self._now_ts()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, deadline = entry
            if deadline is not None and deadline <= now_ts:
                self._store.pop(key, None)
                return None
            return value

    def _kv_set(self, key: str, value: str, *, ex: int) -> None:
        deadline = self._now_ts() + ex
        with self._lock:
            self._store[key] = (value, deadline)


class RedisEdgeAuthCache(_BaseEdgeAuthCache):
    """Redis-backed `EdgeAuthCache` reading write-through Identity keys and cached tokens."""

    def __init__(
        self,
        client: RedisClientProtocol,
        *,
        clock: Clock | None = None,
    ) -> None:
        super().__init__(clock=clock)
        self._client = client

    @classmethod
    def from_url(
        cls,
        redis_url: str,
        *,
        clock: Clock | None = None,
    ) -> RedisEdgeAuthCache:
        """Create a `RedisEdgeAuthCache` connected to `redis_url`."""
        client = Redis.from_url(redis_url, decode_responses=True)
        return cls(cast(RedisClientProtocol, client), clock=clock)

    def _kv_get(self, key: str) -> str | None:
        try:
            raw = cast(str | bytes | bytearray | None, self._client.get(key))
        except RedisError:
            return None
        if raw is None:
            return None
        if isinstance(raw, bytes | bytearray):
            return raw.decode("utf-8")
        return str(raw)

    def _kv_set(self, key: str, value: str, *, ex: int) -> None:
        try:
            self._client.set(key, value, ex=ex)
        except RedisError:
            return


def build_edge_auth_cache(
    redis_url: str | None = None,
    *,
    clock: Clock | None = None,
) -> EdgeAuthCache:
    """Build `RedisEdgeAuthCache` when `REDIS_URL` is configured, else in-memory."""
    resolved = redis_url if redis_url is not None else os.environ.get("REDIS_URL")
    if resolved and resolved.strip():
        return RedisEdgeAuthCache.from_url(resolved.strip(), clock=clock)
    return InMemoryEdgeAuthCache(clock=clock)
