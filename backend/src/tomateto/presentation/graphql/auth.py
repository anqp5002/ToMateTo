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
from tomateto.business.identity.auth_service import AuthResult, AuthService
from tomateto.business.identity.recovery_rate_limit import IdentityRateLimitError
from tomateto.business.identity.registration_service import (
    RegistrationService,
    validate_registration_username,
)
from tomateto.business.identity.session_token_service import ACCESS_SECONDS, unauthenticated
from tomateto.presentation.graphql.common_types import User
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.social.social_types import SuccessPayload


@strawberry.input
class RegisterInput:
    username: str
    email: str
    password: str
    confirm_password: str
    display_name: str


@strawberry.input
class LoginInput:
    email: str
    password: str


@strawberry.input
class VerifyRegistrationInput:
    email: str
    otp: str
    registration_token: str


@strawberry.type
class RegistrationPayload:
    accepted: bool
    registration_token: str


@strawberry.type
class AuthPayload:
    access_token: str
    expires_in_seconds: int
    refresh_token: str
    refresh_expires_in_seconds: int
    user: User


def _service(context: RequestContext) -> AuthService:
    request = context.request
    if request is None:
        raise RuntimeError("Missing request context.")
    state = request.app.state
    session = context.scope.session
    return AuthService(session, state.identity_config, context.clock, state.dummy_hash)


def _registration(context: RequestContext) -> RegistrationService:
    request, tasks = context.request, context.background_tasks
    if request is None or tasks is None:
        raise RuntimeError("Missing registration request context.")
    state = request.app.state
    return RegistrationService(
        context.scope.session,
        _service(context),
        state.identity_config,
        context.clock,
        state.password_blocklist,
        state.recovery_email,
        tasks.add_task,
    )


def _limit(context: RequestContext, name: str, identifier: str | None = None) -> None:
    request = context.request
    if request is None:
        raise RuntimeError("Missing authentication request context.")
    limiter = getattr(request.app.state, name)
    client = request.client
    key = identifier.strip().casefold() if identifier is not None else None
    delay = limiter.reserve(key, client.host if client else "unknown")
    if delay is not None:
        raise IdentityRateLimitError(delay)


def graphql_error(error: DomainError, detail: str | None = None) -> GraphQLError:
    """Lỗi auth giữ `detailCode` riêng; ErrorMapper chung giữ nguyên GraphQLError."""
    if isinstance(error, IdentityRateLimitError):
        return GraphQLError(
            error.message,
            extensions={
                "code": error.code,
                "detailCode": "REQUEST_LIMIT",
                "retryAfterSeconds": error.retry_after_seconds,
            },
        )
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
        expires_in_seconds=ACCESS_SECONDS,
        refresh_token=result.refresh_token,
        refresh_expires_in_seconds=result.refresh_expires_in_seconds,
        user=User(id=strawberry.ID(str(result.user.id)), display_name=result.user.display_name),
    )


@strawberry.type
class AuthQuery:
    @strawberry.field
    def registration_username_available(
        self, info: Info[RequestContext, None], username: str
    ) -> bool:
        try:
            _limit(info.context, "registration_username_limiter")
            username = validate_registration_username(username)
            return _service(info.context).accounts.find_by_login(username) is None
        except DomainError as error:
            raise graphql_error(error) from None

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
    def register(
        self, info: Info[RequestContext, None], input: RegisterInput
    ) -> RegistrationPayload:
        try:
            _limit(info.context, "registration_limiter", input.email)
            ticket = _registration(info.context).start(
                input.email,
                input.password,
                input.confirm_password,
                input.display_name,
                input.username,
            )
            return RegistrationPayload(accepted=True, registration_token=ticket)
        except DomainError as error:
            raise graphql_error(error) from None

    @strawberry.mutation
    def verify_registration(
        self, info: Info[RequestContext, None], input: VerifyRegistrationInput
    ) -> AuthPayload:
        try:
            return payload(
                _registration(info.context).verify(input.email, input.otp, input.registration_token)
            )
        except DomainError as error:
            raise graphql_error(error) from None

    @strawberry.mutation
    def login(self, info: Info[RequestContext, None], input: LoginInput) -> AuthPayload:
        try:
            return payload(
                _service(info.context).login(
                    input.email,
                    input.password,
                    lambda identifier: _limit(info.context, "login_limiter", identifier),
                )
            )
        except DomainError as error:
            raise graphql_error(error, "LOGIN_FAILED") from None

    @strawberry.mutation
    def refresh_session(self, info: Info[RequestContext, None], refresh_token: str) -> AuthPayload:
        try:
            return payload(_service(info.context).refresh(refresh_token))
        except DomainError as error:
            raise graphql_error(error, "SESSION_INVALID") from None

    @strawberry.mutation
    def logout(
        self, info: Info[RequestContext, None], refresh_token: str | None = None
    ) -> SuccessPayload:
        context = info.context
        try:
            request = context.request
            if request is None:
                raise RuntimeError("Missing request context.")
            header = request.headers.get("Authorization", "").split()
            access = header[1] if len(header) == 2 and header[0].lower() == "bearer" else None
            _service(context).logout(access, refresh_token)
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
