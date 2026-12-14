import base64
import hmac
from typing import Any
from uuid import UUID

import httpx
import pytest
from starlette.requests import Request

from tomateto.presentation.graphql.context import RequestContext
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.domain_errors import AuthorizationError, DomainError, IntegrationError
from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.events import InMemoryBus
from tomateto.service_kit.internal_client import FakeInternalClient, InternalClient
from tomateto.service_kit.principal import (
    TEST_KEY,
    principal_from_claims,
    sign,
    sign_for_test,
    verify,
)
from tomateto.services.discovery.app import InternalSessionVerifier


def _context() -> RequestContext:
    from types import SimpleNamespace

    context = RequestContext(
        None, SimpleNamespace(session_verifier=InternalSessionVerifier()), Clock()
    )
    context.request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/graphql",
            "headers": [
                (b"x-request-id", b"request-1"),
                (b"x-principal", sign_for_test(12).encode()),
            ],
        }
    )
    return context


def test_principal_authenticates_content_and_rejects_bad_signatures() -> None:
    header = sign_for_test(12)
    principal = verify(header, TEST_KEY)
    assert principal is not None and principal.user_id == 12
    assert sign(principal, TEST_KEY) == header
    assert verify(None, TEST_KEY) is None
    for candidate in (header + "x", "", "invalid"):
        with pytest.raises(AuthorizationError) as caught:
            verify(candidate, TEST_KEY)
        assert caught.value.code == "UNAUTHENTICATED"
    with pytest.raises(AuthorizationError):
        verify(header, b"wrong-key")


def test_identity_response_becomes_the_signed_header_used_by_content_and_social() -> None:
    jti = str(UUID(int=1))
    principal = principal_from_claims({"userId": "12", "jti": jti, "version": 3})
    payload = b'{"jti":"00000000-0000-0000-0000-000000000001","userId":12,"version":3}'
    encoded = base64.urlsafe_b64encode(payload).rstrip(b"=")
    digest = base64.urlsafe_b64encode(hmac.digest(TEST_KEY, encoded, "sha256")).rstrip(b"=")
    header = (encoded + b"." + digest).decode()
    assert sign(principal, TEST_KEY) == header
    assert verify(header, TEST_KEY) == principal
    with pytest.raises(AuthorizationError):
        verify(header, b"")


def test_internal_client_forwards_headers_retries_get_and_maps_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_client = httpx.Client
    requested: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        if request.method == "POST":
            return httpx.Response(503)
        if request.url.path.endswith("/visible"):
            return httpx.Response(404, json={"code": "NOT_FOUND", "detailCode": "RESOURCE_MISSING"})
        if len(requested) == 1:
            return httpx.Response(502)
        return httpx.Response(200, json={"excludedUserIds": ["12"]})

    def client(**kwargs: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, "Client", client)
    context = _context()
    internal = InternalClient("http://internal.test")
    assert internal.get("/internal/blocks/30", ctx=context) == {"excludedUserIds": ["12"]}
    assert len(requested) == 2
    assert (
        requested[0].headers["x-request-id"] == requested[1].headers["x-request-id"] == "request-1"
    )
    assert requested[0].headers["x-principal"] == requested[1].headers["x-principal"]
    assert 0 < requested[1].extensions["timeout"]["read"] <= 0.3
    with pytest.raises(IntegrationError):
        internal.post("/internal/media/consume", {"ownerId": "12"}, ctx=context)
    assert [req.method for req in requested].count("POST") == 1
    with pytest.raises(DomainError) as caught:
        internal.get("/internal/posts/7/visible?viewer=30", ctx=context)
    assert ErrorMapper().to_graphql_error(caught.value).extensions == {
        "code": "NOT_FOUND",
        "detailCode": "RESOURCE_MISSING",
    }


def test_fake_clients_read_contract_files() -> None:
    assert InMemoryBus.load_sample("PostLiked").data == {
        "postId": "501",
        "likerId": "30",
        "authorId": "12",
        "liked": True,
    }
    internal = FakeInternalClient()
    context = _context()
    assert internal.get("/internal/blocks/12", ctx=context) == {"excludedUserIds": ["30", "41"]}
    assert internal.get("/internal/posts/501/visible?viewer=30", ctx=context) == {
        "visible": True,
        "authorId": "12",
    }
    assert (
        internal.post("/internal/auth/verify", {"token": "example"}, ctx=context)["userId"] == "12"
    )
    internal.set_response("GET", "/internal/blocks/12", {"excludedUserIds": []})
    assert internal.get("/internal/blocks/12", ctx=context) == {"excludedUserIds": []}
