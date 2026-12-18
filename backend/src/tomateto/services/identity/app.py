"""Standalone FastAPI application for the Identity microservice."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import session_factory
from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError, ErrorMapper
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.principal import TEST_KEY, Principal, verify
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.federation import PublicUserBatchReader, schema
from tomateto.services.identity.internal_api import router as identity_internal_router
from tomateto.services.identity.redis_auth_cache import (
    IdentityAuthCache,
    build_identity_auth_cache,
)
from tomateto.services.identity.runtime import configure_identity


class _DefaultSessionVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        _ = raw_token
        raise AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.", code=UNAUTHENTICATED
        )


class IdentityGraphQLScope:
    """Request-scoped dependencies for Identity GraphQL federation resolvers."""

    def __init__(
        self,
        *,
        session_factory_fn: Callable[[], Session] | None = None,
        public_user_reader: PublicUserBatchReader | None = None,
        session_verifier: SessionVerifier | None = None,
    ) -> None:
        self._session_factory = session_factory_fn
        self._session: Session | None = None
        self.public_user_reader = public_user_reader
        self._session_verifier = session_verifier or _DefaultSessionVerifier()

    @property
    def session_verifier(self) -> SessionVerifier:
        return self._session_verifier

    @property
    def session(self) -> Session | None:
        """Lazily open a SQLAlchemy `Session` only when a resolver touches the database."""
        if self._session is None and self._session_factory is not None:
            self._session = self._session_factory()
        return self._session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None


def _resolve_signing_key(application: FastAPI) -> bytes:
    configured = getattr(application.state, "internal_principal_key", None)
    if isinstance(configured, bytes) and configured:
        return configured
    if isinstance(configured, str) and configured:
        return configured.encode("utf-8")
    env_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    return env_key.encode("utf-8") if env_key else TEST_KEY


def _resolve_session_factory(application: FastAPI) -> Callable[[], Session] | None:
    state = application.state
    factory = getattr(state, "identity_session_factory", None) or getattr(
        state, "graphql_session_factory", None
    )
    if factory is not None:
        return cast(Callable[[], Session], factory)
    url = os.environ.get("DATABASE_URL")
    if not url:
        return None
    engine = create_engine(
        url, pool_pre_ping=True, connect_args={"options": "-c search_path=identity -c timezone=UTC"}
    )
    state.identity_engine = engine
    created = session_factory(engine)
    state.identity_session_factory = created
    return created


def _build_principal_from_headers(
    request: Request, signing_key: bytes
) -> tuple[Principal | None, AuthorizationError | None]:
    auth_error_header = request.headers.get("x-auth-error")
    if auth_error_header and auth_error_header.strip():
        return None, AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.", code=UNAUTHENTICATED
        )

    principal_header = request.headers.get("x-principal")
    if principal_header is None:
        return None, None
    if len(request.headers.getlist("x-principal")) != 1 or not principal_header.isascii():
        return None, AuthorizationError("Phiên đăng nhập không hợp lệ.", code=UNAUTHENTICATED)
    principal = verify(principal_header, signing_key)
    if principal is None:
        return None, AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.", code=UNAUTHENTICATED
        )
    return principal, None


def _extract_request_id(request: Request) -> str | None:
    incoming = request.headers.get("x-request-id")
    if incoming and incoming.strip():
        return incoming.strip()
    state = getattr(request, "state", None)
    state_id = getattr(state, "request_id", None) if state is not None else None
    return state_id if isinstance(state_id, str) and state_id else None


def _identity_request_context(request: Request) -> Iterator[RequestContext]:
    application = request.app
    state = application.state
    clock = getattr(state, "identity_clock", None)
    if not isinstance(clock, Clock):
        clock = Clock()

    signing_key = _resolve_signing_key(application)
    principal, auth_error = _build_principal_from_headers(request, signing_key)
    public_user_reader = getattr(state, "public_user_reader", None)
    scope = IdentityGraphQLScope(
        session_factory_fn=_resolve_session_factory(application),
        public_user_reader=cast(PublicUserBatchReader | None, public_user_reader),
    )
    try:
        yield RequestContext(
            principal,
            scope,
            clock,
            auth_error=auth_error,
            request_id=_extract_request_id(request),
        )
    finally:
        scope.close()


def create_identity_app(
    *,
    session_factory_fn: Callable[[], Session] | None = None,
    identity_service: IdentityService | None = None,
    public_user_reader: PublicUserBatchReader | None = None,
    identity_config: IdentityConfig | None = None,
    internal_principal_key: bytes | None = None,
    clock: Clock | None = None,
    auth_cache: IdentityAuthCache | None = None,
) -> FastAPI:
    """Build the standalone FastAPI application for the Identity service."""
    mapper = ErrorMapper()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if identity_config is not None or (os.getenv("JWT_SECRET") and os.getenv("OTP_PEPPER")):
            configure_identity(application, identity_config)
        # GraphQL and /internal/auth/verify must use the same schema even on a cold start.
        _resolve_session_factory(application)
        try:
            yield
        finally:
            engine = getattr(application.state, "identity_engine", None)
            if engine is not None:
                engine.dispose()
                del application.state.identity_engine
                del application.state.identity_session_factory

    application = FastAPI(title="ToMateTo Identity Service", version="0.1.0", lifespan=lifespan)

    # Eagerly populate app.state so `httpx.ASGITransport` works even without ASGI lifespan.
    if internal_principal_key is not None:
        application.state.internal_principal_key = internal_principal_key
    else:
        raw_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
        application.state.internal_principal_key = raw_key.encode("utf-8") if raw_key else TEST_KEY
    if identity_config is not None:
        application.state.identity_config = identity_config
    if session_factory_fn is not None:
        application.state.identity_session_factory = session_factory_fn
    if identity_service is not None:
        application.state.identity_service = identity_service
    if public_user_reader is not None:
        application.state.public_user_reader = public_user_reader
    application.state.identity_clock = clock or Clock()
    application.state.identity_auth_cache = auth_cache or build_identity_auth_cache()

    @application.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        incoming = request.headers.get("x-request-id")
        req_id = incoming.strip() if incoming and incoming.strip() else str(uuid4())
        request.state.request_id = req_id
        response = await call_next(request)
        if (
            request.url.path == "/graphql"
            and response.status_code == 400
            and response.headers.get("content-type", "").startswith("text/plain")
        ):
            response = JSONResponse(
                mapper.to_http_body(DomainError("VALIDATION_FAILED")), status_code=400
            )
        response.headers["X-Request-Id"] = req_id
        return response

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        if request.url.path == "/graphql" and error.status_code == 400:
            return JSONResponse(
                mapper.to_http_body(DomainError("VALIDATION_FAILED")), status_code=400
            )
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    application.include_router(identity_internal_router)
    application.include_router(
        GraphQLRouter(schema, context_getter=_identity_request_context),
        prefix="/graphql",
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe for the Identity service (never touches the DB)."""
        return {"status": "ok"}

    return application


app = create_identity_app()
