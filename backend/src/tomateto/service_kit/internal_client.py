"""HTTP clients for the internal API contracts of ToMateTo."""

import json
import math
import re
from copy import deepcopy
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from tomateto.service_kit.domain_errors import API_ERROR_CODES, DomainError, IntegrationError
from tomateto.service_kit.events import CONTRACTS

if TYPE_CHECKING:
    from tomateto.presentation.graphql.context import RequestContext

_RETRY_STATUS = frozenset({502, 503, 504})
_INTEGRATION_MESSAGE = "Dịch vụ nội bộ tạm thời chưa sẵn sàng."
_DEFAULT_CODES = {
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION_FAILED",
}


def _headers(ctx: "RequestContext") -> dict[str, str]:
    request = ctx.request
    if request is None:
        return {"x-request-id": uuid4().hex}
    request_id = request.headers.get("x-request-id") or getattr(request.state, "request_id", None)
    if not request_id:
        request.state.request_id = request_id = uuid4().hex
    headers = {"x-request-id": request_id}
    principal = ctx.principal_header or request.headers.get("x-principal")
    if principal is not None:
        headers["x-principal"] = principal
    return headers


def _response(response: httpx.Response) -> dict[str, Any]:
    try:
        value = response.json()
    except ValueError:
        value = None
    if response.status_code == 200 and isinstance(value, dict):
        return value
    default = _DEFAULT_CODES.get(response.status_code)
    if default is not None:
        body = value if isinstance(value, dict) else {}
        code, detail = body.get("code"), body.get("detailCode")
        raise DomainError(
            "Yêu cầu không thực hiện được.",
            code=code if isinstance(code, str) and code in API_ERROR_CODES else default,
            detail_code=detail if isinstance(detail, str) else None,
        )
    raise IntegrationError(_INTEGRATION_MESSAGE)


class InternalClient:
    def __init__(self, base_url: str, *, timeout_s: float = 0.3) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("An HTTP(S) internal base URL is required.")
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("The request timeout must be positive.")
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def get(self, path: str, *, ctx: "RequestContext") -> dict[str, Any]:
        return self._request("GET", path, None, ctx)

    def post(self, path: str, body: dict[str, Any], *, ctx: "RequestContext") -> dict[str, Any]:
        return self._request("POST", path, body, ctx)

    def _request(
        self, method: str, path: str, body: dict[str, Any] | None, ctx: "RequestContext"
    ) -> dict[str, Any]:
        if not path.startswith("/internal/") or "\\" in path:
            raise ValueError("Expected an internal API path.")
        deadline = monotonic() + self._timeout_s
        # Retry one read on a transient failure. A write may already have succeeded.
        attempts = 2 if method == "GET" else 1
        headers = _headers(ctx)
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            for attempt in range(attempts):
                remaining = min(self._timeout_s, deadline - monotonic())
                if remaining <= 0:
                    break
                try:
                    response = client.request(
                        method, self._base_url + path, headers=headers, json=body, timeout=remaining
                    )
                except httpx.TransportError:
                    continue
                if response.status_code in _RETRY_STATUS and attempt + 1 < attempts:
                    continue
                return _response(response)
        raise IntegrationError(_INTEGRATION_MESSAGE)


class FakeInternalClient(InternalClient):
    """Load a fixture or override one method-and-path response in tests."""

    def __init__(self) -> None:
        super().__init__("http://internal.test")
        self._responses: dict[tuple[str, str], dict[str, Any]] = {}

    def set_response(self, method: str, path: str, response: dict[str, Any]) -> None:
        self._responses[(method.upper(), path)] = response

    def _request(
        self, method: str, path: str, body: dict[str, Any] | None, ctx: "RequestContext"
    ) -> dict[str, Any]:
        response = self._responses.get((method, path))
        if response is not None:
            return deepcopy(response)
        route = urlsplit(path).path
        canonical = re.sub(r"^/internal/blocks/[0-9]+$", "/internal/blocks/userId", route)
        canonical = re.sub(
            r"^/internal/posts/[0-9]+/visible$", "/internal/posts/id/visible", canonical
        )
        for candidate in (route, canonical):
            name = method.lower() + "_" + re.sub(r"[^a-zA-Z0-9_-]", "_", candidate.strip("/"))
            sample = CONTRACTS / "internal" / f"{name}.json"
            if sample.is_file():
                value = json.loads(sample.read_text(encoding="utf-8"))
                if isinstance(value, dict):
                    return value
        raise IntegrationError(_INTEGRATION_MESSAGE)
