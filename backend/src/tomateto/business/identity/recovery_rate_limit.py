"""Local rate limiter for recovery sends, shared by all requests in one API process."""

import hashlib
import hmac
import math
from collections import deque
from threading import Lock
from time import monotonic


class RecoveryRateLimit:
    def __init__(self, secret: str, limit: int = 3, window_seconds: int = 3600) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("Recovery send limit and window must be positive.")
        self._secret = secret.encode()
        self._limit = limit
        self._window = window_seconds
        self._entries: dict[bytes, deque[float]] = {}
        self._lock = Lock()
        self._cleanup_at = 0.0
        self._capacity = 20_000

    def reserve(self, email: str, address: str) -> int | None:
        keys = [
            hmac.digest(self._secret, value.encode(), hashlib.sha256)
            for value in (f"email:{email}", f"ip:{address}")
        ]
        with self._lock:
            now = monotonic()
            threshold = now - self._window
            if now >= self._cleanup_at:
                self._entries = {
                    key: bucket
                    for key, bucket in self._entries.items()
                    if bucket and bucket[-1] > threshold
                }
                self._cleanup_at = now + min(60, self._window)
            buckets = [self._entries.get(key, deque()) for key in keys]
            for bucket in buckets:
                while bucket and bucket[0] <= threshold:
                    bucket.popleft()
            delay = max(
                (
                    bucket[0] + self._window - now
                    for bucket in buckets
                    if len(bucket) >= self._limit
                ),
                default=0.0,
            )
            if delay:
                return math.ceil(delay)
            if len(self._entries) + sum(key not in self._entries for key in keys) > self._capacity:
                return math.ceil(self._cleanup_at - now)
            for key, bucket in zip(keys, buckets, strict=True):
                bucket.append(now)
                self._entries[key] = bucket
            return None
