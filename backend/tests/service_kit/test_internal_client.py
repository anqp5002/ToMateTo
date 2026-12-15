"""Tests for `tomateto.service_kit.internal_client` using `httpx.MockTransport`."""

from __future__ import annotations

import json
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import (
    FORBIDDEN,
    UNAUTHENTICATED,
    AuthorizationError,
    BusinessRuleError,
    IntegrationError,
    NotFoundError,
    ValidationError,
)
from tomateto.service_kit.graphql_context import RequestContext, RequestScope, SessionVerifier
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.principal import TEST_KEY, Principal, verify


class _DummyVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("not called")


class _DummyScope:
    session_verifier: SessionVerifier = _DummyVerifier()


def _make_ctx(
    *,
    user_id: int | None = 12,
    request_id: str | None = "req-123",
) -> RequestContext:
    principal = Principal(user_id=user_id, jti=uuid4(), version=2) if user_id is not None else None
    return RequestContext(
        principal,
        cast(RequestScope, _DummyScope()),
        Clock(),
        request_id=request_id,
    )


def test_internal_client_get_and_post_attach_request_id_and_signed_principal() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"excludedUserIds": ["30"]})
        return httpx.Response(200, json={"mediaId": "m1", "url": "/media/m1"})

    ctx = _make_ctx(user_id=12, request_id="req-abc")
    with InternalClient(
        "http://content.internal",
        signing_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    ) as client:
        blocks = client.get("/internal/blocks/12", ctx=ctx)
        media = client.post(
            "/internal/media/consume",
            {"uploadId": "u1", "ownerId": "12", "purpose": "AVATAR"},
            ctx=ctx,
        )

    assert blocks == {"excludedUserIds": ["30"]}
    assert media == {"mediaId": "m1", "url": "/media/m1"}
    assert len(captured) == 2

    for req in captured:
        assert req.headers["x-request-id"] == "req-abc"
        verified = verify(req.headers.get("x-principal"), TEST_KEY)
        assert verified is not None
        assert verified.user_id == 12
        assert verified.version == 2

    assert json.loads(captured[1].content.decode("utf-8")) == {
        "uploadId": "u1",
        "ownerId": "12",
        "purpose": "AVATAR",
    }


def test_internal_client_generates_request_id_and_omits_principal_for_guest() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"visible": True})

    ctx = _make_ctx(user_id=None, request_id=None)
    with InternalClient(
        "http://content.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        res = client.get("/internal/posts/501/visible", ctx=ctx)

    assert res == {"visible": True}
    assert "x-principal" not in captured[0].headers
    assert UUID(captured[0].headers["x-request-id"])


def test_internal_client_fails_closed_when_signing_key_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INTERNAL_PRINCIPAL_KEY", raising=False)
    ctx = _make_ctx(user_id=12)

    with InternalClient(
        "http://content.internal",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
    ) as client:
        with pytest.raises(IntegrationError):
            client.get("/internal/blocks/12", ctx=ctx)


def test_internal_client_maps_timeout_and_network_errors_to_integration_error() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    ctx = _make_ctx(user_id=None)
    with InternalClient(
        "http://discovery.internal",
        timeout_s=0.3,
        transport=httpx.MockTransport(timeout_handler),
    ) as client:
        with pytest.raises(IntegrationError):
            client.get("/internal/trending/posts", ctx=ctx)


@pytest.mark.parametrize(
    ("status_code", "payload", "expected_type", "expected_code"),
    [
        (401, {"code": "UNAUTHENTICATED"}, AuthorizationError, UNAUTHENTICATED),
        (403, {"code": "FORBIDDEN"}, AuthorizationError, FORBIDDEN),
        (404, {}, NotFoundError, "NOT_FOUND"),
        (409, {"code": "ALREADY_EXISTS"}, BusinessRuleError, "ALREADY_EXISTS"),
        (
            422,
            {"code": "VALIDATION_FAILED", "detailCode": "IMAGE_PURPOSE"},
            ValidationError,
            "VALIDATION_FAILED",
        ),
        (503, {}, IntegrationError, "INTEGRATION_UNAVAILABLE"),
    ],
)
def test_internal_client_maps_http_error_statuses(
    status_code: int,
    payload: dict[str, object],
    expected_type: type[Exception],
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    ctx = _make_ctx(user_id=12)
    with InternalClient(
        "http://content.internal",
        signing_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(expected_type) as caught:
            client.get("/internal/posts/501/visible", ctx=ctx)

    err = caught.value
    assert getattr(err, "code", None) == expected_code
    if status_code == 422:
        assert isinstance(err, ValidationError)
        assert err.field_errors[0].code == "IMAGE_PURPOSE"


@pytest.mark.parametrize("failure", [502, 503, 504, None])
def test_retry_transient_get_once_with_same_context_and_remaining_budget(
    monkeypatch: pytest.MonkeyPatch, failure: int | None
) -> None:
    captured: list[httpx.Request] = []
    monkeypatch.setattr("tomateto.service_kit.internal_client.monotonic", iter([1.0, 1.2]).__next__)

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if len(captured) == 1:
            if failure is None:
                raise httpx.ConnectError("disconnected", request=request)
            return httpx.Response(failure)
        return httpx.Response(200, json={"excludedUserIds": []})

    with InternalClient(
        "http://social.internal", signing_key=TEST_KEY, transport=httpx.MockTransport(handler)
    ) as client:
        assert client.get("/internal/blocks/12", ctx=_make_ctx(request_id=None)) == {
            "excludedUserIds": []
        }

    first, second = captured
    assert first.headers["x-request-id"] == second.headers["x-request-id"]
    assert first.headers["x-principal"] == second.headers["x-principal"]
    assert first.extensions["timeout"]["read"] == pytest.approx(0.3)
    assert second.extensions["timeout"]["read"] == pytest.approx(0.1)


@pytest.mark.parametrize(
    ("method", "status", "elapsed", "expected_calls"),
    [("GET", 503, 0.31, 1), ("GET", 503, 0.05, 2), ("POST", 503, 0.01, 1), ("GET", 404, 0.01, 1)],
)
def test_retry_limits(
    monkeypatch: pytest.MonkeyPatch, method: str, status: int, elapsed: float, expected_calls: int
) -> None:
    captured: list[httpx.Request] = []
    monkeypatch.setattr(
        "tomateto.service_kit.internal_client.monotonic", iter([0.0, elapsed]).__next__
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(status, json={})

    with InternalClient(
        "http://content.internal", signing_key=TEST_KEY, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(NotFoundError if status == 404 else IntegrationError):
            if method == "POST":
                client.post("/internal/media/consume", {}, ctx=_make_ctx())
            else:
                client.get("/internal/posts/501/visible", ctx=_make_ctx())
    assert len(captured) == expected_calls
