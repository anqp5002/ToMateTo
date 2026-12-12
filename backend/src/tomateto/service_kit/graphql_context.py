"""Per-request GraphQL context. Missing header means guest; invalid header is an error."""

from __future__ import annotations

from typing import Protocol

from starlette.requests import Request
from strawberry.fastapi import BaseContext

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError
from tomateto.service_kit.principal import Principal


def _unauthenticated() -> AuthorizationError:
    return AuthorizationError("Phiên đăng nhập không hợp lệ hoặc đã hết hạn.", code=UNAUTHENTICATED)


class SessionVerifier(Protocol):
    def verify_session(self, raw_token: str) -> Principal: ...


class RequestScope(Protocol):
    @property
    def session_verifier(self) -> SessionVerifier: ...


class RequestContext(BaseContext):
    """Per-request GraphQL execution context."""

    def __init__(
        self,
        principal: Principal | None,
        scope: RequestScope,
        clock: Clock,
        auth_error: AuthorizationError | None = None,
        *,
        request_id: str | None = None,
    ) -> None:
        super().__init__()
        self.principal = principal
        self.scope = scope
        self.clock = clock
        # 5.2-A §2.3: an invalid token is reported as GraphQL errors in HTTP 200.
        self.auth_error = auth_error
        self.request_id = request_id


class ContextFactory:
    """Build `RequestContext` from an incoming Starlette/FastAPI request."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def build(self, request: Request, scope: RequestScope) -> RequestContext:
        authorization = request.headers.get("Authorization")
        request_id = _extract_request_id(request)
        principal = None
        if authorization is not None:
            parts = authorization.split()
            if len(parts) != 2 or parts[0].lower() != "bearer":
                raise _unauthenticated()
            principal = scope.session_verifier.verify_session(parts[1])
        return RequestContext(principal, scope, self._clock, request_id=request_id)

    def build_lenient(self, request: Request, scope: RequestScope) -> RequestContext:
        """Like `build`, but keep an invalid token as `auth_error` instead of raising."""
        request_id = _extract_request_id(request)
        try:
            return self.build(request, scope)
        except AuthorizationError as error:
            return RequestContext(None, scope, self._clock, auth_error=error, request_id=request_id)


def require_principal(context: RequestContext) -> Principal:
    """Return the authenticated `Principal` or raise `UNAUTHENTICATED`."""
    if context.principal is None:
        raise _unauthenticated()
    return context.principal


def _extract_request_id(request: Request) -> str | None:
    header = request.headers.get("x-request-id")
    if header:
        return header
    state = getattr(request, "state", None)
    state_id = getattr(state, "request_id", None) if state is not None else None
    return state_id if isinstance(state_id, str) and state_id else None
