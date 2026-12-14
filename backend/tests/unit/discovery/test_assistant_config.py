"""Configuration is explicit and does not leak the provider credential."""

import pytest

from tomateto.services.discovery.business.assistant.config import AssistantConfig


def test_config_loads_settings_without_exposing_key() -> None:
    config = AssistantConfig.from_env(
        {
            "AI_PROVIDER_URL": "https://example.invalid/api",
            "AI_PROVIDER_KEY": "fixture-secret",
            "TRENDING_TAGS_ENABLED": "true",
        }
    )
    assert config.tags_enabled and config.provider_key == "fixture-secret"
    assert "fixture-secret" not in repr(config)


@pytest.mark.parametrize(
    "settings",
    [
        {"AI_PROVIDER_URL": "https://example.invalid"},
        {"AI_PROVIDER_URL": "http://example.invalid", "AI_PROVIDER_KEY": "fixture"},
        {"AI_TIMEOUT_SECONDS": "26"},
        {"ASSISTANT_DEFAULT_LATITUDE": "91"},
        {"TRENDING_TAGS_ENABLED": "yes"},
    ],
)
def test_config_rejects_invalid_values(settings: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        AssistantConfig.from_env(settings)
