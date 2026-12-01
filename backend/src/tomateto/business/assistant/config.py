"""Configuration for assistant integration and proposed trending options."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def _boolean(values: Mapping[str, str], name: str, *, default: bool = False) -> bool:
    raw = values.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false.")
    return normalized == "true"


@dataclass(frozen=True, slots=True)
class AssistantConfig:
    provider_url: str | None = None
    provider_key: str | None = field(default=None, repr=False)
    timeout_seconds: float = 25.0
    default_latitude: float = 21.0285
    default_longitude: float = 105.8542
    tags_enabled: bool = False
    circuit_breaker_enabled: bool = False
    circuit_failure_threshold: int = 5
    circuit_recovery_seconds: float = 30.0

    def __post_init__(self) -> None:
        if bool(self.provider_url) != bool(self.provider_key):
            raise ValueError("AI_PROVIDER_URL and AI_PROVIDER_KEY must be set together.")
        if self.provider_url:
            parsed = urlsplit(self.provider_url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("AI_PROVIDER_URL must be HTTPS without embedded credentials.")
        if not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 25:
            raise ValueError("AI timeout must be between 0 and 25 seconds.")
        if not (-90 <= self.default_latitude <= 90 and -180 <= self.default_longitude <= 180):
            raise ValueError("Default location is invalid.")
        if self.circuit_failure_threshold < 1 or not math.isfinite(self.circuit_recovery_seconds):
            raise ValueError("Circuit breaker configuration is invalid.")
        if self.circuit_recovery_seconds <= 0:
            raise ValueError("Circuit breaker recovery must be positive.")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "AssistantConfig":
        source = os.environ if env is None else env
        return cls(
            provider_url=source.get("AI_PROVIDER_URL") or None,
            provider_key=source.get("AI_PROVIDER_KEY") or None,
            timeout_seconds=float(source.get("AI_TIMEOUT_SECONDS", "25")),
            default_latitude=float(source.get("ASSISTANT_DEFAULT_LATITUDE", "21.0285")),
            default_longitude=float(source.get("ASSISTANT_DEFAULT_LONGITUDE", "105.8542")),
            tags_enabled=_boolean(source, "TRENDING_TAGS_ENABLED"),
            circuit_breaker_enabled=_boolean(source, "AI_CIRCUIT_BREAKER_ENABLED"),
            circuit_failure_threshold=int(source.get("AI_CIRCUIT_FAILURE_THRESHOLD", "5")),
            circuit_recovery_seconds=float(source.get("AI_CIRCUIT_RECOVERY_SECONDS", "30")),
        )
