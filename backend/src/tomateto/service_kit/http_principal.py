"""Shared HTTP `x-principal` / `x-auth-error` verification and subgraph FastAPI helpers."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from threading import Lock
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from graphql import GraphQLError
from sqlalchemy import event
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from strawberry.federation import Schema as FederationSchema
from strawberry.types import ExecutionContext
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, resolve_database_url, session_factory
from tomateto.service_kit.errors import (
    API_ERROR_CODES,
    UNAUTHENTICATED,
    AuthorizationError,
    BaseDomainError,
    ErrorMapper,
    SharedAuthorizationError,
    SharedDomainError,
)
from tomateto.service_kit.graphql_context import RequestContext, RequestScope, SessionVerifier
from tomateto.service_kit.principal import TEST_KEY, Principal, verify

PRINCIPAL_HEADER = "x-principal"
AUTH_ERROR_HEADER = "x-auth-error"
REQUEST_ID_HEADER = "x-request-id"

_SAFE_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


class NullSessionVerifier(SessionVerifier):
    """Fail-closed `SessionVerifier` for standalone subgraphs behind Edge Proxy."""

    def verify_session(self, raw_token: str) -> Principal:
        _ = raw_token
        raise AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
            code=UNAUTHENTICATED,
        )


def resolve_internal_principal_key(target: Any = None) -> bytes:
    """Resolve HMAC signing key from `app.state`, `INTERNAL_PRINCIPAL_KEY`, or `TEST_KEY`."""
    state = getattr(target, "state", None)
    if state is None:
        app = getattr(target, "app", None)
        state = getattr(app, "state", None) if app is not None else None
    configured = getattr(state, "internal_principal_key", None) if state is not None else None
    if isinstance(configured, bytes | bytearray) and configured:
        return bytes(configured)
    if isinstance(configured, str) and configured.strip():
        return configured.strip().encode("utf-8")

    env_raw = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    if env_raw:
        return env_raw.encode("utf-8")
    return TEST_KEY


def extract_request_id(request: Request) -> str | None:
    """Return `x-request-id` from request headers or `request.state.request_id`."""
    header = request.headers.get(REQUEST_ID_HEADER)
    if header and header.strip():
        return header.strip()
    state = getattr(request, "state", None)
    state_id = getattr(state, "request_id", None) if state is not None else None
    return state_id if isinstance(state_id, str) and state_id else None


def read_http_principal(
    request: Request,
    *,
    key: bytes | None = None,
) -> tuple[Principal | None, AuthorizationError | None]:
    """Read and verify `x-principal` and `x-auth-error` headers on an incoming HTTP request."""
    raw_auth_error = request.headers.get(AUTH_ERROR_HEADER)
    if raw_auth_error is not None and raw_auth_error.strip():
        code = raw_auth_error.strip().upper()
        resolved_code = code if code in API_ERROR_CODES else UNAUTHENTICATED
        return None, AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
            code=resolved_code,
        )

    raw_principal = request.headers.get(PRINCIPAL_HEADER)
    if raw_principal is None or not raw_principal.strip():
        return None, None

    signing_key = key if key is not None else resolve_internal_principal_key(request)
    principal = verify(raw_principal, signing_key)
    if principal is None:
        return None, AuthorizationError(
            "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
            code=UNAUTHENTICATED,
        )
    return principal, None


def build_principal_context(
    request: Request,
    scope: RequestScope,
    *,
    clock: Clock | None = None,
    key: bytes | None = None,
) -> RequestContext:
    """Build a GraphQL `RequestContext` from Edge-signed `x-principal` / `x-auth-error`."""
    principal, auth_error = read_http_principal(request, key=key)
    return RequestContext(
        principal=principal,
        scope=scope,
        clock=clock or Clock(),
        auth_error=auth_error,
        request_id=extract_request_id(request),
    )


def optional_http_principal(request: Request, *, key: bytes | None = None) -> Principal | None:
    """Return verified `Principal` for REST routes, `None` for guest, or raise 401."""
    principal, auth_error = read_http_principal(request, key=key)
    if auth_error is not None:
        raise SharedAuthorizationError(auth_error.code)
    return principal


def require_http_principal(request: Request, *, key: bytes | None = None) -> Principal:
    """Return verified `Principal` for REST routes or raise `UNAUTHENTICATED`."""
    principal = optional_http_principal(request, key=key)
    if principal is None:
        raise SharedAuthorizationError(UNAUTHENTICATED)
    return principal


class SubgraphSchema(FederationSchema):
    """Federation schema that maps domain errors and short-circuits `x-auth-error`."""

    def process_errors(
        self,
        errors: list[GraphQLError],
        execution_context: ExecutionContext | None = None,
    ) -> None:
        mapper = ErrorMapper()
        for error in errors:
            original = error.original_error
            if original is None or isinstance(original, GraphQLError):
                continue
            mapped = mapper.to_graphql_error(original)
            error.message = mapped.message
            error.extensions = dict(mapped.extensions or {})
        super().process_errors(errors, execution_context=execution_context)

    def execute_sync(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        auth_error = getattr(context_value, "auth_error", None)
        if auth_error is not None:
            return ExecutionResult(data=None, errors=[ErrorMapper().to_graphql_error(auth_error)])
        return super().execute_sync(
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )

    async def execute(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        auth_error = getattr(context_value, "auth_error", None)
        if auth_error is not None:
            return ExecutionResult(data=None, errors=[ErrorMapper().to_graphql_error(auth_error)])
        return await super().execute(
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )


def lazy_session_factory(
    application: FastAPI,
    *,
    state_attr: str,
    engine_attr: str,
    schema: str | None = None,
) -> Callable[[], Session]:
    """Return or lazily create a thread-safe SQLAlchemy `Session` factory on `app.state`."""
    state = application.state
    existing = getattr(state, state_attr, None)
    if existing is not None:
        return cast(Callable[[], Session], existing)

    lock = getattr(state, "_session_factory_lock", None)
    if lock is None:
        lock = Lock()
        state._session_factory_lock = lock

    with lock:
        existing = getattr(state, state_attr, None)
        if existing is not None:
            return cast(Callable[[], Session], existing)

        database_url = os.environ.get("DATABASE_URL") or resolve_database_url()
        if not database_url:
            raise HTTPException(status_code=503, detail="Cơ sở dữ liệu chưa được cấu hình.")

        engine = make_engine(database_url)
        if schema is not None:
            if not _SAFE_SCHEMA_NAME.match(schema):
                raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")

            @event.listens_for(engine, "connect")
            def _set_search_path(dbapi_connection: Any, _: Any) -> None:
                with dbapi_connection.cursor() as cursor:
                    cursor.execute(f'SET search_path TO "{schema}", public, pg_catalog')

        state_factory = session_factory(engine)
        setattr(state, engine_attr, engine)
        setattr(state, state_attr, state_factory)
        return cast(Callable[[], Session], state_factory)


def install_service_http_handlers(
    application: FastAPI,
    *,
    graphql_path: str = "/graphql",
    media_prefix: str | None = None,
) -> None:
    """Install request-id middleware and shared `ErrorMapper` HTTP exception handlers."""
    mapper = ErrorMapper()

    @application.middleware("http")
    async def _request_id_middleware(request: Request, call_next: Any) -> Any:
        incoming_id = request.headers.get(REQUEST_ID_HEADER)
        request.state.request_id = (
            incoming_id.strip() if incoming_id and incoming_id.strip() else str(uuid4())
        )
        response = await call_next(request)
        if (
            request.url.path == graphql_path
            and response.status_code == 400
            and response.headers.get("content-type", "").startswith("text/plain")
        ):
            response = JSONResponse(
                mapper.to_http_body(SharedDomainError("VALIDATION_FAILED")),
                status_code=400,
            )
        response.headers["X-Request-Id"] = request.state.request_id
        return response

    @application.exception_handler(BaseDomainError)
    async def _domain_error(_: Request, error: BaseDomainError) -> JSONResponse:
        return JSONResponse(
            mapper.to_http_body(error),
            status_code=mapper.to_http_status(error),
        )

    @application.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, error: RequestValidationError) -> Any:
        if media_prefix and request.url.path.startswith(media_prefix):
            return JSONResponse(
                mapper.to_http_body(SharedDomainError("VALIDATION_FAILED")),
                status_code=400,
            )
        return await request_validation_exception_handler(request, error)

    @application.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, error: StarletteHTTPException) -> Any:
        if request.url.path == graphql_path and error.status_code == 400:
            return JSONResponse(
                mapper.to_http_body(SharedDomainError("VALIDATION_FAILED")),
                status_code=400,
            )
        if media_prefix and request.url.path.startswith(media_prefix):
            safe = SharedDomainError(
                "VALIDATION_FAILED" if error.status_code == 400 else "NOT_FOUND"
            )
            return JSONResponse(mapper.to_http_body(safe), status_code=error.status_code)
        return await http_exception_handler(request, error)

    @application.exception_handler(Exception)
    async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
        if media_prefix and request.url.path.startswith(media_prefix):
            req_id = getattr(request.state, "request_id", str(uuid4()))
            return JSONResponse(
                mapper.to_http_body(error),
                status_code=500,
                headers={"X-Request-Id": req_id},
            )
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


__all__ = [
    "AUTH_ERROR_HEADER",
    "NullSessionVerifier",
    "PRINCIPAL_HEADER",
    "REQUEST_ID_HEADER",
    "SubgraphSchema",
    "build_principal_context",
    "extract_request_id",
    "install_service_http_handlers",
    "lazy_session_factory",
    "optional_http_principal",
    "read_http_principal",
    "require_http_principal",
    "resolve_internal_principal_key",
]
