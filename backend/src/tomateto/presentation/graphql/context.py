"""Per-request context. Missing header means guest; invalid header is an error."""

from typing import Protocol

from starlette.requests import Request
from strawberry.fastapi import BaseContext

from tomateto.domain.value.principal import Principal
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.domain_errors import AuthorizationError, DomainError
from tomateto.service_kit.principal import unauthenticated


class SessionVerifier(Protocol):
    def verify_session(self, raw_token: str) -> Principal: ...


class RequestScope(Protocol):
    @property
    def session_verifier(self) -> SessionVerifier: ...


class RequestContext(BaseContext):
    def __init__(
        self,
        principal: Principal | None,
        scope: RequestScope,
        clock: Clock,
        auth_error: DomainError | None = None,
    ) -> None:
        super().__init__()
        self.principal = principal
        self.scope = scope
        self.clock = clock
        # 5.2-A §2.3: an invalid token is reported as GraphQL errors in HTTP 200.
        self.auth_error = auth_error
        self.principal_header: str | None = None


class ContextFactory:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def build(self, request: Request, scope: RequestScope) -> RequestContext:
        authorization = request.headers.get("Authorization")
        principal = None
        if authorization is not None:
            parts = authorization.split()
            if len(parts) != 2 or parts[0].lower() != "bearer":
                raise unauthenticated()
            principal = scope.session_verifier.verify_session(parts[1])
        return RequestContext(principal, scope, self._clock)

    def build_lenient(self, request: Request, scope: RequestScope) -> RequestContext:
        """Like `build`, but keep an invalid token as `auth_error` instead of raising."""
        try:
            return self.build(request, scope)
        except AuthorizationError as error:
            return RequestContext(None, scope, self._clock, auth_error=error)


def require_principal(context: RequestContext) -> Principal:
    if context.principal is None:
        raise unauthenticated()
    return context.principal
