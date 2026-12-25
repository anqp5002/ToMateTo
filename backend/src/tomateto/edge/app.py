"""Thin Edge Auth & Reverse Proxy standing in front of Apollo Router and Content `/media/*`."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from tomateto.edge.auth_cache import (
    CacheStatus,
    EdgeAuthCache,
    build_edge_auth_cache,
)
from tomateto.service_kit.errors import (
    UNAUTHENTICATED,
    ErrorMapper,
    SharedAuthorizationError,
    SharedIntegrationError,
)
from tomateto.service_kit.flow_trace import trace_step
from tomateto.service_kit.principal import TEST_KEY, Principal, sign

_SPOOFABLE_HEADERS: frozenset[str] = frozenset({"x-principal", "x-auth-error"})
_HOP_BY_HOP_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
        "content-encoding",
    }
)


_DEFAULT_DEV_CORS_REGEX = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return ()
    return tuple(item.strip().rstrip("/") for item in raw.split(",") if item.strip())


def _env_flag(name: str, *, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class EdgeConfig:
    """Configuration for the Edge Auth & Reverse Proxy."""

    identity_url: str = "http://identity:8000"
    router_url: str = "http://router:4000"
    content_url: str = "http://content:8000"
    signing_key: bytes = field(default=TEST_KEY, repr=False)
    verify_timeout_s: float = 0.3
    proxy_timeout_s: float = 10.0
    redis_url: str | None = None
    jwt_secret: str | None = field(default=None, repr=False)
    forward_unauthenticated_graphql: bool = True
    cors_origins: tuple[str, ...] = ()
    cors_origin_regex: str | None = _DEFAULT_DEV_CORS_REGEX

    @classmethod
    def from_env(cls) -> EdgeConfig:
        """Build `EdgeConfig` from process environment variables."""
        raw_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
        signing_key = raw_key.encode("utf-8") if raw_key else TEST_KEY
        jwt_secret = os.environ.get("EDGE_JWT_SECRET") or os.environ.get("JWT_SECRET") or None
        explicit_origins = _parse_cors_origins(os.environ.get("CORS_ORIGINS"))
        return cls(
            identity_url=os.environ.get("IDENTITY_URL", "http://identity:8000").rstrip("/"),
            router_url=os.environ.get("ROUTER_URL", "http://router:4000").rstrip("/"),
            content_url=os.environ.get("CONTENT_URL", "http://content:8000").rstrip("/"),
            signing_key=signing_key,
            verify_timeout_s=float(os.environ.get("EDGE_VERIFY_TIMEOUT_S", "0.3")),
            proxy_timeout_s=float(os.environ.get("EDGE_PROXY_TIMEOUT_S", "10.0")),
            redis_url=os.environ.get("REDIS_URL"),
            jwt_secret=jwt_secret,
            forward_unauthenticated_graphql=_env_flag(
                "EDGE_FORWARD_UNAUTHENTICATED_GRAPHQL", default=True
            ),
            cors_origins=explicit_origins,
            cors_origin_regex=None if explicit_origins else _DEFAULT_DEV_CORS_REGEX,
        )


class _AuthVerifyUnavailableError(Exception):
    """Raised when `identity` `/internal/auth/verify` fails with 5xx or transport error."""


class _UnauthenticatedTokenError(Exception):
    """Raised when a bearer token is malformed, invalid, expired, or revoked."""


def _extract_bearer_token(authorization: str | None) -> str | None:
    """Return `None` for guest, raw token for `Bearer <tok>`, or raise on malformed header."""
    if authorization is None:
        return None
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise _UnauthenticatedTokenError()
    return parts[1]


def _resolve_request_id(request: Request) -> str:
    incoming = request.headers.get("x-request-id")
    if incoming and incoming.strip():
        return incoming.strip()
    return str(uuid4())


def _clean_outbound_headers(
    headers: Iterable[tuple[str, str]],
    *,
    request_id: str,
    signed_principal: str | None = None,
    auth_error: str | None = None,
) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for name, value in headers:
        lowered = name.lower()
        if lowered in _SPOOFABLE_HEADERS or lowered in _HOP_BY_HOP_HEADERS:
            continue
        cleaned[lowered] = value
    cleaned["x-request-id"] = request_id
    if signed_principal is not None:
        cleaned["x-principal"] = signed_principal
    elif auth_error is not None:
        cleaned["x-auth-error"] = auth_error
    return cleaned


def _clean_response_headers(
    headers: httpx.Headers,
    *,
    request_id: str,
) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for name, value in headers.items():
        lowered = name.lower()
        if lowered in _HOP_BY_HOP_HEADERS:
            continue
        cleaned[name] = value
    cleaned["X-Request-Id"] = request_id
    return cleaned


def _parse_verify_payload(payload: Any) -> Principal | None:
    if not isinstance(payload, dict):
        return None
    try:
        user_id = int(payload["userId"])
        jti = UUID(str(payload["jti"]))
        version = int(payload["version"])
    except (KeyError, TypeError, ValueError):
        return None
    if user_id <= 0 or version < 0:
        return None
    return Principal(user_id=user_id, jti=jti, version=version)


def _graphql_error_response(
    mapper: ErrorMapper,
    error: Exception,
    *,
    request_id: str,
) -> JSONResponse:
    gql_error = mapper.to_graphql_error(error)
    body: dict[str, Any] = {
        "data": None,
        "errors": [
            {
                "message": gql_error.message,
                "extensions": dict(gql_error.extensions or {}),
            }
        ],
    }
    return JSONResponse(body, status_code=200, headers={"X-Request-Id": request_id})


def _rest_error_response(
    mapper: ErrorMapper,
    error: Exception,
    *,
    request_id: str,
) -> JSONResponse:
    return JSONResponse(
        mapper.to_http_body(error),
        status_code=mapper.to_http_status(error),
        headers={"X-Request-Id": request_id},
    )


async def _authenticate_request(
    *,
    authorization: str | None,
    request_id: str,
    config: EdgeConfig,
    cache: EdgeAuthCache,
    identity_client: httpx.AsyncClient,
) -> Principal | None:
    raw_token = _extract_bearer_token(authorization)
    if raw_token is None:
        return None

    cached = cache.lookup_token(raw_token, jwt_secret=config.jwt_secret)
    if cached.status == CacheStatus.HIT and cached.principal is not None:
        return cached.principal
    if cached.status == CacheStatus.INVALID:
        raise _UnauthenticatedTokenError()

    try:
        resp = await identity_client.post(
            "/internal/auth/verify",
            json={"token": raw_token},
            headers={"x-request-id": request_id},
        )
    except httpx.HTTPError as exc:
        raise _AuthVerifyUnavailableError() from exc

    if resp.status_code == 401:
        raise _UnauthenticatedTokenError()
    if resp.status_code >= 500 or resp.status_code != 200:
        raise _AuthVerifyUnavailableError()

    try:
        payload = resp.json()
    except ValueError as exc:
        raise _AuthVerifyUnavailableError() from exc

    principal = _parse_verify_payload(payload)
    if principal is None:
        raise _AuthVerifyUnavailableError()

    cache.store_verified(raw_token, principal)
    return principal


def create_edge_app(
    *,
    config: EdgeConfig | None = None,
    auth_cache: EdgeAuthCache | None = None,
    identity_transport: httpx.AsyncBaseTransport | None = None,
    router_transport: httpx.AsyncBaseTransport | None = None,
    content_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create the Edge Auth & Reverse Proxy FastAPI app with optional ASGI transports."""
    resolved_config = config or EdgeConfig.from_env()
    mapper = ErrorMapper()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await application.state.identity_client.aclose()
            await application.state.router_client.aclose()
            await application.state.content_client.aclose()

    application = FastAPI(title="ToMateTo Edge Proxy", version="0.1.0", lifespan=lifespan)
    if resolved_config.cors_origins or resolved_config.cors_origin_regex:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_config.cors_origins),
            allow_origin_regex=(
                None if resolved_config.cors_origins else resolved_config.cors_origin_regex
            ),
            allow_credentials=False,
            allow_methods=["GET", "POST", "HEAD", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
            expose_headers=["X-Request-Id"],
        )
    application.state.edge_config = resolved_config
    application.state.edge_auth_cache = auth_cache or build_edge_auth_cache(
        resolved_config.redis_url
    )
    application.state.identity_client = httpx.AsyncClient(
        base_url=resolved_config.identity_url,
        timeout=resolved_config.verify_timeout_s,
        transport=identity_transport,
    )
    application.state.router_client = httpx.AsyncClient(
        base_url=resolved_config.router_url,
        timeout=resolved_config.proxy_timeout_s,
        transport=router_transport,
    )
    application.state.content_client = httpx.AsyncClient(
        base_url=resolved_config.content_url,
        timeout=resolved_config.proxy_timeout_s,
        transport=content_transport,
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe for the Edge proxy."""
        return {"status": "ok"}

    @application.api_route("/graphql", methods=["GET", "POST"])
    async def proxy_graphql(request: Request) -> Response:
        """Authenticate caller, strip spoofed headers, and proxy `/graphql` to Apollo Router."""
        request_id = _resolve_request_id(request)
        cfg: EdgeConfig = request.app.state.edge_config
        cache: EdgeAuthCache = request.app.state.edge_auth_cache
        identity_client: httpx.AsyncClient = request.app.state.identity_client
        router_client: httpx.AsyncClient = request.app.state.router_client

        signed_principal: str | None = None
        auth_error: str | None = None
        try:
            principal = await _authenticate_request(
                authorization=request.headers.get("authorization"),
                request_id=request_id,
                config=cfg,
                cache=cache,
                identity_client=identity_client,
            )
            if principal is not None:
                signed_principal = sign(principal, cfg.signing_key)
        except _UnauthenticatedTokenError:
            if not cfg.forward_unauthenticated_graphql:
                return _graphql_error_response(
                    mapper,
                    SharedAuthorizationError(UNAUTHENTICATED),
                    request_id=request_id,
                )
            auth_error = UNAUTHENTICATED
        except _AuthVerifyUnavailableError:
            return _graphql_error_response(
                mapper,
                SharedIntegrationError(),
                request_id=request_id,
            )

        outbound_headers = _clean_outbound_headers(
            request.headers.items(),
            request_id=request_id,
            signed_principal=signed_principal,
            auth_error=auth_error,
        )
        body = await request.body()
        trace_step("edge.forward", request_id=request_id)
        try:
            upstream = await router_client.request(
                request.method,
                "/graphql",
                params=request.query_params,
                headers=outbound_headers,
                content=body,
            )
        except httpx.HTTPError:
            return _graphql_error_response(
                mapper,
                SharedIntegrationError(),
                request_id=request_id,
            )
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=_clean_response_headers(upstream.headers, request_id=request_id),
        )

    @application.api_route("/media/{media_path:path}", methods=["GET", "HEAD", "POST"])
    async def proxy_media(media_path: str, request: Request) -> Response:
        """Authenticate caller (401 JSON on invalid token) and proxy `/media/*` to Content."""
        request_id = _resolve_request_id(request)
        cfg: EdgeConfig = request.app.state.edge_config
        cache: EdgeAuthCache = request.app.state.edge_auth_cache
        identity_client: httpx.AsyncClient = request.app.state.identity_client
        content_client: httpx.AsyncClient = request.app.state.content_client

        try:
            principal = await _authenticate_request(
                authorization=request.headers.get("authorization"),
                request_id=request_id,
                config=cfg,
                cache=cache,
                identity_client=identity_client,
            )
        except _UnauthenticatedTokenError:
            return _rest_error_response(
                mapper,
                SharedAuthorizationError(UNAUTHENTICATED),
                request_id=request_id,
            )
        except _AuthVerifyUnavailableError:
            return _rest_error_response(
                mapper,
                SharedIntegrationError(),
                request_id=request_id,
            )

        if principal is None and request.method not in {"GET", "HEAD"}:
            return _rest_error_response(
                mapper,
                SharedAuthorizationError(UNAUTHENTICATED),
                request_id=request_id,
            )

        signed_principal = sign(principal, cfg.signing_key) if principal is not None else None
        outbound_headers = _clean_outbound_headers(
            request.headers.items(),
            request_id=request_id,
            signed_principal=signed_principal,
        )
        body = await request.body()
        target_path = f"/media/{media_path}" if media_path else "/media/"
        try:
            upstream = await content_client.request(
                request.method,
                target_path,
                params=request.query_params,
                headers=outbound_headers,
                content=body,
            )
        except httpx.HTTPError:
            return _rest_error_response(
                mapper,
                SharedIntegrationError(),
                request_id=request_id,
            )
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=_clean_response_headers(upstream.headers, request_id=request_id),
        )

    return application


app = create_edge_app()
