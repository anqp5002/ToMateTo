"""Unit tests for Edge CORS preflight handling (Flutter Web compatibility)."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from tomateto.edge.app import EdgeConfig, create_edge_app
from tomateto.edge.auth_cache import InMemoryEdgeAuthCache


def _make_client(config: EdgeConfig | None = None) -> TestClient:
    def _router_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"__typename": "Query"}})

    def _content_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok")

    def _identity_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "UNAUTHENTICATED"})

    app = create_edge_app(
        config=config or EdgeConfig(),
        auth_cache=InMemoryEdgeAuthCache(),
        identity_transport=httpx.MockTransport(_identity_handler),
        router_transport=httpx.MockTransport(_router_handler),
        content_transport=httpx.MockTransport(_content_handler),
    )
    return TestClient(app)


def test_preflight_graphql_allows_loopback_dev_origin() -> None:
    client = _make_client()
    origin = "http://localhost:51234"
    res = client.options(
        "/graphql",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == origin
    assert "POST" in res.headers.get("access-control-allow-methods", "")


def test_preflight_media_allows_loopback_ip_origin() -> None:
    client = _make_client()
    origin = "http://127.0.0.1:4200"
    res = client.options(
        "/media/uploads",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == origin


def test_preflight_blocks_untrusted_origin_by_default() -> None:
    client = _make_client()
    res = client.options(
        "/graphql",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in res.headers


def test_explicit_cors_origins_env_overrides_loopback_regex(monkeypatch: object) -> None:
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setenv("CORS_ORIGINS", "https://app.tomateto.vn, https://admin.tomateto.vn/")
    cfg = EdgeConfig.from_env()
    assert cfg.cors_origins == ("https://app.tomateto.vn", "https://admin.tomateto.vn")
    assert cfg.cors_origin_regex is None

    client = _make_client(cfg)
    allowed = client.options(
        "/graphql",
        headers={
            "Origin": "https://app.tomateto.vn",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "https://app.tomateto.vn"

    denied = client.options(
        "/graphql",
        headers={
            "Origin": "http://localhost:51234",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in denied.headers
