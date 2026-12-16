"""Local rate limiter for recovery sends, shared by all requests in one API process."""

import hashlib
import hmac
import math
from collections import deque
from threading import Lock
from time import monotonic

from tomateto.service_kit.errors import RATE_LIMITED, BusinessRuleError


class IdentityRateLimitError(BusinessRuleError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.", code=RATE_LIMITED)
        self.retry_after_seconds = retry_after_seconds


class RecoveryRateLimit:
    def __init__(
        self, secret: str, limit: int = 3, window_seconds: int = 3600, ip_limit: int | None = None
    ) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("Recovery send limit and window must be positive.")
        self._secret = secret.encode()
        self._limit = limit
        self._ip_limit = limit if ip_limit is None else ip_limit
        if self._ip_limit < 1:
            raise ValueError("IP limit must be positive.")
        self._window = window_seconds
        self._entries: dict[bytes, deque[float]] = {}
        self._lock = Lock()
        self._cleanup_at = 0.0
        self._capacity = 20_000

    def reserve(self, email: str | None, address: str) -> int | None:
        limits = [(f"ip:{address}", self._ip_limit)]
        if email is not None:
            limits.append((f"email:{email}", self._limit))
        keys = [hmac.digest(self._secret, value.encode(), hashlib.sha256) for value, _ in limits]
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
                    for bucket, (_, limit) in zip(buckets, limits, strict=True)
                    if len(bucket) >= limit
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
