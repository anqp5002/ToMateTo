import pytest

from tomateto.business.identity.device_login_limit import DeviceLoginLimit
from tomateto.business.identity.recovery_rate_limit import IdentityRateLimitError


def test_device_cooldown_increases_and_success_resets_it(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1_000.0
    monkeypatch.setattr(
        "tomateto.services.identity.business.device_login_limit.monotonic", lambda: now
    )
    limiter = DeviceLoginLimit("test-pepper")
    key = limiter.key("a" * 32, "person@example.test")
    other = limiter.key("b" * 32, "person@example.test")
    assert key is not None and other is not None
    assert limiter.key("invalid", "person@example.test") is None

    for seconds in (60, 120):
        for _ in range(5):
            limiter.check(key)
            limiter.failed(key)
        with pytest.raises(IdentityRateLimitError) as error:
            limiter.check(key)
        assert error.value.retry_after_seconds == seconds
        limiter.check(other)
        now += seconds

    limiter.succeeded(key)
    for _ in range(5):
        limiter.failed(key)
    with pytest.raises(IdentityRateLimitError) as error:
        limiter.check(key)
    assert error.value.retry_after_seconds == 60
