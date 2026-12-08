"""Short cooldowns for failed password checks from one installation."""

import hmac
import math
import re
from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from tomateto.services.identity.business.recovery_rate_limit import IdentityRateLimitError


@dataclass
class _Attempts:
    failures: deque[float] = field(default_factory=deque)
    blocked_until: float = 0.0
    last_failure: float = 0.0
    cooldown: int = 0


class DeviceLoginLimit:
    def __init__(self, secret: str) -> None:
        self._secret = secret.encode()
        self._entries: dict[bytes, _Attempts] = {}
        self._lock = Lock()
        self._next_cleanup = 0.0

    def key(self, device_id: str | None, account: str) -> bytes | None:
        if device_id is None or re.fullmatch(r"[A-Za-z0-9_-]{32}", device_id) is None:
            return None
        return hmac.digest(self._secret, f"device-login:{device_id}:{account}".encode(), "sha256")

    def check(self, key: bytes) -> None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and (delay := entry.blocked_until - monotonic()) > 0:
                raise IdentityRateLimitError(math.ceil(delay))

    def failed(self, key: bytes) -> None:
        with self._lock:
            now = monotonic()
            if now >= self._next_cleanup:
                self._entries = {
                    k: entry for k, entry in self._entries.items() if now - entry.last_failure < 900
                }
                self._next_cleanup = now + 60
            entry = self._entries.get(key)
            if entry is None or now - entry.last_failure >= 900:
                if entry is None and len(self._entries) >= 20_000:
                    return
                entry = self._entries[key] = _Attempts()
            if entry.blocked_until > now:
                return
            entry.last_failure = now
            while entry.failures and now - entry.failures[0] >= 300:
                entry.failures.popleft()
            entry.failures.append(now)
            if len(entry.failures) >= 5:
                entry.cooldown = min(300, max(60, entry.cooldown * 2))
                entry.blocked_until = now + entry.cooldown
                entry.failures.clear()

    def succeeded(self, key: bytes) -> None:
        with self._lock:
            self._entries.pop(key, None)
