"""GraphQL Identity operations, composed into the shared root schema.

Resolvers read the common `RequestContext` (session, clock, verified principal)
instead of owning a second schema/context. Login/register/logout run on a fresh
`AuthService` built from `app.state`; `viewer` reuses the principal that
`request_context` already verified, so a token is parsed once per request.
"""

from dataclasses import asdict

import strawberry
from graphql import GraphQLError
from strawberry.types import Info

from tomateto._stubs.errors import DomainError
from tomateto.business.identity.auth_service import SESSION_SECONDS, AuthResult, AuthService
from tomateto.business.identity.session_token_service import unauthenticated
from tomateto.presentation.graphql.common_types import User
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.social.social_types import SuccessPayload


@strawberry.input
class RegisterInput:
    email: str
    password: str
    display_name: str


@strawberry.input
class LoginInput:
    email: str
    password: str


@strawberry.type
class AuthPayload:
    access_token: str
    expires_in_seconds: int
    user: User


def _service(context: RequestContext) -> AuthService:
    request = context.request
    if request is None:
        raise RuntimeError("Missing request context.")
    state = request.app.state
    session = context.scope.session
    return AuthService(session, state.identity_config, context.clock, state.dummy_hash)


def graphql_error(error: DomainError, detail: str | None = None) -> GraphQLError:
    """Lỗi auth giữ `detailCode` riêng; ErrorMapper chung giữ nguyên GraphQLError."""
    return GraphQLError(
        error.message,
        extensions={
            "code": error.code,
            "fieldErrors": [asdict(field) for field in error.field_errors],
            **({"detailCode": detail} if detail else {}),
        },
    )


def payload(result: AuthResult) -> AuthPayload:
    return AuthPayload(
        access_token=result.token,
        expires_in_seconds=SESSION_SECONDS,
        user=User(id=strawberry.ID(str(result.user.id)), display_name=result.user.display_name),
    )


@strawberry.type
class AuthQuery:
    @strawberry.field
    def viewer(self, info: Info[RequestContext, None]) -> User | None:
        context = info.context
        try:
            principal = context.principal
            if principal is None:
                raise unauthenticated()
            user = _service(context).accounts.find_by_id(principal.user_id)
            if user is None or not user.is_active:
                raise unauthenticated()
            return User(id=strawberry.ID(str(user.id)), display_name=user.display_name)
        except DomainError as error:
            raise graphql_error(error, "SESSION_INVALID") from None


@strawberry.type
class AuthMutation:
    @strawberry.mutation
    def register(self, info: Info[RequestContext, None], input: RegisterInput) -> AuthPayload:
        try:
            return payload(
                _service(info.context).register(input.email, input.password, input.display_name)
            )
        except DomainError as error:
            raise graphql_error(error) from None

    @strawberry.mutation
    def login(self, info: Info[RequestContext, None], input: LoginInput) -> AuthPayload:
        try:
            return payload(_service(info.context).login(input.email, input.password))
        except DomainError as error:
            raise graphql_error(error, "LOGIN_FAILED") from None

    @strawberry.mutation
    def logout(self, info: Info[RequestContext, None]) -> SuccessPayload:
        context = info.context
        try:
            request = context.request
            if request is None:
                raise RuntimeError("Missing request context.")
            header = request.headers.get("Authorization", "").split()
            if len(header) != 2 or header[0].lower() != "bearer":
                raise unauthenticated()
            # Revocation is idempotent: a revoked/expired-but-parseable token still succeeds.
            _service(context).logout(header[1])
            return SuccessPayload(success=True)
        except DomainError as error:
            raise graphql_error(error, "SESSION_INVALID") from None


__all__ = [
    "AuthMutation",
    "AuthPayload",
    "AuthQuery",
    "LoginInput",
    "RegisterInput",
    "graphql_error",
    "payload",
]
