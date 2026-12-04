"""GraphQL inputs and resolvers for UC-03."""

import strawberry
from fastapi import Request
from graphql import GraphQLError
from strawberry.types import Info

from tomateto._stubs.errors import DomainError
from tomateto.business.identity.password_recovery_service import (
    GRANT_SECONDS,
    PasswordRecoveryService,
    RecoveryRateLimitError,
)
from tomateto.presentation.graphql.auth import graphql_error
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.social.social_types import SuccessPayload


def _service(context: RequestContext) -> PasswordRecoveryService:
    request, tasks = context.request, context.background_tasks
    if not isinstance(request, Request) or tasks is None:
        raise RuntimeError("Recovery requires an HTTP request context.")
    state = request.app.state
    return PasswordRecoveryService(
        context.scope.session,
        state.identity_config,
        context.clock,
        state.recovery_email,
        state.recovery_limiter,
        tasks.add_task,
    )


@strawberry.input
class RequestPasswordResetInput:
    email: str


@strawberry.input
class ResendResetOtpInput:
    email: str


@strawberry.input
class VerifyPasswordResetOtpInput:
    email: str
    otp: str


@strawberry.input
class ResetPasswordInput:
    reset_token: str
    new_password: str
    confirm_password: str


@strawberry.type
class AcceptedPayload:
    accepted: bool
    retry_after_seconds: int | None = None


@strawberry.type
class ResetGrant:
    reset_token: str
    expires_in_seconds: int


def _error(error: DomainError) -> GraphQLError:
    if isinstance(error, RecoveryRateLimitError):
        mapped = graphql_error(error, "REQUEST_LIMIT")
        mapped.extensions = {
            **(mapped.extensions or {}),
            "retryAfterSeconds": error.retry_after_seconds,
        }
        return mapped
    return graphql_error(error)


def _request(context: RequestContext, email: str) -> AcceptedPayload:
    client = context.request.client if context.request is not None else None
    try:
        _service(context).request_reset(email, client.host if client else "unknown")
    except DomainError as error:
        raise _error(error) from None
    return AcceptedPayload(accepted=True)


@strawberry.type
class RecoveryMutation:
    @strawberry.mutation
    def request_password_reset(
        self, info: Info[RequestContext, None], input: RequestPasswordResetInput
    ) -> AcceptedPayload:
        return _request(info.context, input.email)

    @strawberry.mutation
    def resend_reset_otp(
        self, info: Info[RequestContext, None], input: ResendResetOtpInput
    ) -> AcceptedPayload:
        return _request(info.context, input.email)

    @strawberry.mutation
    def verify_password_reset_otp(
        self, info: Info[RequestContext, None], input: VerifyPasswordResetOtpInput
    ) -> ResetGrant:
        try:
            token = _service(info.context).verify_otp(input.email, input.otp)
        except DomainError as error:
            raise _error(error) from None
        return ResetGrant(reset_token=token, expires_in_seconds=GRANT_SECONDS)

    @strawberry.mutation
    def reset_password(
        self, info: Info[RequestContext, None], input: ResetPasswordInput
    ) -> SuccessPayload:
        try:
            _service(info.context).reset_password(
                input.reset_token, input.new_password, input.confirm_password
            )
        except DomainError as error:
            raise _error(error) from None
        return SuccessPayload(success=True)
