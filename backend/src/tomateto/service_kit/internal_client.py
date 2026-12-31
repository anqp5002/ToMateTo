"""Synchronous HTTP internal service client with timeout and signed principal."""

from __future__ import annotations

import os
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx

from tomateto.service_kit.errors import IntegrationError, map_http_error
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.principal import (
    sign,
    sign_guest_post,
    sign_guest_read,
    sign_service_call,
)


class InternalClient:
    """HTTP client for synchronous service-to-service internal calls."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = 0.3,
        signing_key: bytes | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._signing_key = signing_key
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=timeout_s,
            transport=transport,
            trust_env=False,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> InternalClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get(self, path: str, *, ctx: RequestContext) -> dict[str, Any]:
        """Issue a GET request carrying `x-request-id` and signed `x-principal`."""
        return self._request("GET", path, ctx=ctx)

    def get_public(self, path: str, *, ctx: RequestContext) -> dict[str, Any]:
        """Authenticated user or signed guest read on an explicitly public resource."""
        return self._request("GET", path, ctx=ctx, allow_guest=True)

    def post(self, path: str, body: dict[str, Any], *, ctx: RequestContext) -> dict[str, Any]:
        """Issue a POST request carrying `x-request-id` and signed `x-principal`."""
        return self._request("POST", path, ctx=ctx, json_body=body)

    def post_public(
        self, path: str, body: dict[str, Any], *, ctx: RequestContext
    ) -> dict[str, Any]:
        """Authenticated user or signed guest POST lookup on an explicitly public endpoint."""
        return self._request("POST", path, ctx=ctx, json_body=body, allow_guest=True)

    def post_service(
        self,
        path: str,
        body: dict[str, Any],
        *,
        service: str,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Issue an internal service-authenticated POST request (no user principal)."""
        rid = request_id or str(uuid4())
        headers = {
            "x-request-id": rid,
            "x-principal": sign_service_call(service, path, rid, self._resolve_signing_key()),
        }
        return self._send_with_headers("POST", path, headers=headers, json_body=body)

    def _request(
        self,
        method: str,
        path: str,
        *,
        ctx: RequestContext,
        json_body: dict[str, Any] | None = None,
        allow_guest: bool = False,
    ) -> dict[str, Any]:
        headers = self._build_headers(ctx)
        if allow_guest and ctx.principal is None:
            signer = sign_guest_post if method == "POST" else sign_guest_read
            headers["x-principal"] = signer(
                path, headers["x-request-id"], self._resolve_signing_key()
            )
        return self._send_with_headers(method, path, headers=headers, json_body=json_body)

    def _send_with_headers(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Retry a transient read once within the original budget. A write may
        # already have committed even if its response never reached the caller.
        deadline = monotonic() + self._timeout_s
        for attempt in range(2):
            remaining = self._timeout_s if attempt == 0 else deadline - monotonic()
            if remaining <= 0:
                raise IntegrationError("Dịch vụ nội bộ không khả dụng.")
            can_retry = method == "GET" and attempt == 0
            try:
                response = self._client.request(
                    method, path, headers=headers, json=json_body, timeout=remaining
                )
            except httpx.HTTPError as exc:
                if can_retry and isinstance(exc, httpx.TransportError):
                    continue
                raise IntegrationError("Dịch vụ nội bộ không khả dụng.") from exc
            if can_retry and response.status_code in {502, 503, 504}:
                continue
            break

        if response.status_code >= 400:
            body: dict[str, Any] = {}
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    body = parsed
            except ValueError:
                body = {}
            raise map_http_error(response.status_code, body)

        try:
            payload = response.json()
        except ValueError as exc:
            raise IntegrationError("Phản hồi dịch vụ nội bộ không hợp lệ.") from exc
        if not isinstance(payload, dict):
            raise IntegrationError("Phản hồi dịch vụ nội bộ không đúng định dạng.")
        return payload

    def _build_headers(self, ctx: RequestContext) -> dict[str, str]:
        headers: dict[str, str] = {"x-request-id": _resolve_request_id(ctx)}
        if ctx.principal is not None:
            key = self._resolve_signing_key()
            headers["x-principal"] = sign(ctx.principal, key)
        return headers

    def _resolve_signing_key(self) -> bytes:
        if self._signing_key:
            return self._signing_key
        raw = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").encode("utf-8")
        if not raw:
            raise IntegrationError("Thiếu cấu hình khóa ký nội bộ.")
        return raw


def _resolve_request_id(ctx: RequestContext) -> str:
    ctx_request_id = getattr(ctx, "request_id", None)
    if isinstance(ctx_request_id, str) and ctx_request_id:
        return ctx_request_id
    request = getattr(ctx, "request", None)
    if request is not None:
        header = request.headers.get("x-request-id")
        if isinstance(header, str) and header:
            return header
        state = getattr(request, "state", None)
        state_id = getattr(state, "request_id", None) if state is not None else None
        if isinstance(state_id, str) and state_id:
            return state_id
    return str(uuid4())
