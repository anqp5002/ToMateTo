"""Write-through Redis auth cache for Identity (`revoked_tokens` & `token_version`)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from threading import Lock
from typing import Any, Final, Protocol, cast
from uuid import UUID

from redis import Redis
from redis.exceptions import RedisError

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.principal import SessionClaims, SessionToken
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.domain.user import User

DEFAULT_VERSION_TTL_S: Final[int] = 7 * 24 * 60 * 60
DEFAULT_INACTIVE_TTL_S: Final[int] = 7 * 24 * 60 * 60


class AuthCacheKeys:
    """Shared Redis key builders for Identity write-through and Edge auth lookups."""

    REVOKED_PREFIX: Final[str] = "auth:revoked:"
    TOKEN_VERSION_PREFIX: Final[str] = "auth:token_version:"  # noqa: S105
    INACTIVE_PREFIX: Final[str] = "auth:inactive:"

    @classmethod
    def revoked(cls, jti: UUID | str) -> str:
        """Return the Redis key storing a revoked session JTI."""
        return f"{cls.REVOKED_PREFIX}{jti}"

    @classmethod
    def token_version(cls, user_id: int) -> str:
        """Return the Redis key storing a user's current `token_version`."""
        return f"{cls.TOKEN_VERSION_PREFIX}{user_id}"

    @classmethod
    def inactive(cls, user_id: int) -> str:
        """Return the Redis key marking a deactivated user."""
        return f"{cls.INACTIVE_PREFIX}{user_id}"


class RedisClientProtocol(Protocol):
    """Minimal synchronous Redis client subset used by auth caches."""

    def get(self, name: str) -> Any: ...

    def set(self, name: str, value: str, *, ex: int | None = None) -> Any: ...

    def delete(self, *names: str) -> Any: ...


class IdentityAuthCache(Protocol):
    """Write-through cache contract updated by Identity on login, logout, and password changes."""

    def write_login(self, user_id: int, token_version: int) -> None: ...

    def write_logout(
        self, jti: UUID | str, expires_at: datetime, *, now: datetime | None = None
    ) -> None: ...

    def write_token_version(self, user_id: int, token_version: int) -> None: ...

    def write_deactivated(self, user_id: int) -> None: ...

    def is_revoked(self, jti: UUID | str) -> bool: ...

    def get_token_version(self, user_id: int) -> int | None: ...

    def is_inactive(self, user_id: int) -> bool: ...


def _compute_revocation_ttl(expires_at: datetime, current_now: datetime) -> int | None:
    exp_utc = expires_at.astimezone(UTC) if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
    now_utc = current_now.astimezone(UTC) if current_now.tzinfo else current_now.replace(tzinfo=UTC)
    seconds = int((exp_utc - now_utc).total_seconds())
    return seconds if seconds > 0 else None


class InMemoryIdentityAuthCache:
    """Thread-safe in-memory auth cache for local runs and Redis-free tests."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        backing_store: dict[str, tuple[str, float | None]] | None = None,
        lock: Lock | None = None,
        version_ttl_s: int = DEFAULT_VERSION_TTL_S,
        inactive_ttl_s: int = DEFAULT_INACTIVE_TTL_S,
    ) -> None:
        self._clock = clock or Clock()
        self._store = backing_store if backing_store is not None else {}
        self._lock = lock or Lock()
        self._version_ttl_s = version_ttl_s
        self._inactive_ttl_s = inactive_ttl_s

    def _now_ts(self) -> float:
        return self._clock.now().astimezone(UTC).timestamp()

    def _set(self, key: str, value: str, *, ex: int | None = None) -> None:
        deadline = self._now_ts() + ex if ex is not None else None
        with self._lock:
            self._store[key] = (value, deadline)

    def _get(self, key: str) -> str | None:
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

    def _delete(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._store.pop(key, None)

    def write_login(self, user_id: int, token_version: int) -> None:
        self._delete(AuthCacheKeys.inactive(user_id))
        self._set(AuthCacheKeys.token_version(user_id), str(token_version), ex=self._version_ttl_s)

    def write_logout(
        self, jti: UUID | str, expires_at: datetime, *, now: datetime | None = None
    ) -> None:
        ttl_s = _compute_revocation_ttl(expires_at, now or self._clock.now())
        if ttl_s is not None:
            self._set(AuthCacheKeys.revoked(jti), "1", ex=ttl_s)

    def write_token_version(self, user_id: int, token_version: int) -> None:
        self._set(AuthCacheKeys.token_version(user_id), str(token_version), ex=self._version_ttl_s)

    def write_deactivated(self, user_id: int) -> None:
        self._set(AuthCacheKeys.inactive(user_id), "1", ex=self._inactive_ttl_s)

    def is_revoked(self, jti: UUID | str) -> bool:
        return self._get(AuthCacheKeys.revoked(jti)) is not None

    def get_token_version(self, user_id: int) -> int | None:
        raw = self._get(AuthCacheKeys.token_version(user_id))
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def is_inactive(self, user_id: int) -> bool:
        return self._get(AuthCacheKeys.inactive(user_id)) is not None


class RedisIdentityAuthCache:
    """Write-through Redis cache for `auth:revoked:*`, `auth:token_version:*`, `auth:inactive:*`."""

    def __init__(
        self,
        client: RedisClientProtocol,
        *,
        clock: Clock | None = None,
        version_ttl_s: int = DEFAULT_VERSION_TTL_S,
        inactive_ttl_s: int = DEFAULT_INACTIVE_TTL_S,
    ) -> None:
        self._client = client
        self._clock = clock or Clock()
        self._version_ttl_s = version_ttl_s
        self._inactive_ttl_s = inactive_ttl_s

    @classmethod
    def from_url(
        cls,
        redis_url: str,
        *,
        clock: Clock | None = None,
        version_ttl_s: int = DEFAULT_VERSION_TTL_S,
        inactive_ttl_s: int = DEFAULT_INACTIVE_TTL_S,
    ) -> RedisIdentityAuthCache:
        """Create a `RedisIdentityAuthCache` connected to `redis_url`."""
        client = Redis.from_url(redis_url, decode_responses=True)
        return cls(
            cast(RedisClientProtocol, client),
            clock=clock,
            version_ttl_s=version_ttl_s,
            inactive_ttl_s=inactive_ttl_s,
        )

    def write_login(self, user_id: int, token_version: int) -> None:
        """Write current `token_version` and clear inactive flag on login."""
        try:
            self._client.delete(AuthCacheKeys.inactive(user_id))
            self._client.set(
                AuthCacheKeys.token_version(user_id),
                str(token_version),
                ex=self._version_ttl_s,
            )
        except RedisError:
            return

    def write_logout(
        self, jti: UUID | str, expires_at: datetime, *, now: datetime | None = None
    ) -> None:
        """Write revoked `jti` with TTL matching the token's remaining lifetime."""
        ttl_s = _compute_revocation_ttl(expires_at, now or self._clock.now())
        if ttl_s is None:
            return
        try:
            self._client.set(AuthCacheKeys.revoked(jti), "1", ex=ttl_s)
        except RedisError:
            return

    def write_token_version(self, user_id: int, token_version: int) -> None:
        """Update cached `token_version` after password change or version bump."""
        try:
            self._client.set(
                AuthCacheKeys.token_version(user_id),
                str(token_version),
                ex=self._version_ttl_s,
            )
        except RedisError:
            return

    def write_deactivated(self, user_id: int) -> None:
        """Mark user deactivated in Redis so Edge rejects existing tokens immediately."""
        try:
            self._client.set(AuthCacheKeys.inactive(user_id), "1", ex=self._inactive_ttl_s)
        except RedisError:
            return

    def is_revoked(self, jti: UUID | str) -> bool:
        """Return `True` if `jti` is recorded as revoked in Redis."""
        try:
            raw = self._client.get(AuthCacheKeys.revoked(jti))
        except RedisError:
            return False
        return raw is not None

    def get_token_version(self, user_id: int) -> int | None:
        """Return cached `token_version` for `user_id`, or `None` on miss/error."""
        try:
            key = AuthCacheKeys.token_version(user_id)
            raw = cast(str | bytes | bytearray | None, self._client.get(key))
        except RedisError:
            return None
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def is_inactive(self, user_id: int) -> bool:
        """Return `True` if `user_id` is marked deactivated in Redis."""
        try:
            raw = self._client.get(AuthCacheKeys.inactive(user_id))
        except RedisError:
            return False
        return raw is not None


class WriteThroughAuthFacade:
    """Coordinate `IdentityService` session mutations with write-through `IdentityAuthCache`."""

    def __init__(
        self,
        identity_service: IdentityService,
        token_service: SessionTokenService,
        cache: IdentityAuthCache,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._identity = identity_service
        self._tokens = token_service
        self._cache = cache
        self._clock = clock or Clock()

    def issue_on_login(self, user: User) -> SessionToken:
        """Issue a session token and cache `token_version` write-through."""
        token = self._tokens.issue(user)
        self._cache.write_login(user.id, user.token_version)
        return token

    def revoke_on_logout(self, raw_token: str) -> SessionClaims:
        """Revoke a session in DB and write-through `revoked_tokens` to Redis."""
        claims = self._identity.parse_session(raw_token)
        self._identity.revoke_session(raw_token)
        self._cache.write_logout(claims.jti, claims.expires_at, now=self._clock.now())
        return claims

    def record_password_changed(self, user_id: int, new_token_version: int) -> None:
        """Propagate bumped `token_version` to Redis after password reset/change."""
        self._cache.write_token_version(user_id, new_token_version)

    def record_user_deactivated(self, user_id: int) -> None:
        """Propagate user deactivation to Redis."""
        self._cache.write_deactivated(user_id)


def build_identity_auth_cache(
    redis_url: str | None = None,
    *,
    clock: Clock | None = None,
) -> IdentityAuthCache:
    """Build `RedisIdentityAuthCache` when `REDIS_URL` is configured, else in-memory."""
    resolved = redis_url if redis_url is not None else os.environ.get("REDIS_URL")
    if resolved and resolved.strip():
        return RedisIdentityAuthCache.from_url(resolved.strip(), clock=clock)
    return InMemoryIdentityAuthCache(clock=clock)
