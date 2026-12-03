"""GraphQL inputs and resolvers for UC-03."""

from typing import Protocol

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


class RecoveryContext(Protocol):
    @property
    def recovery(self) -> PasswordRecoveryService: ...

    @property
    def http_request(self) -> Request: ...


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


@strawberry.type
class SuccessPayload:
    success: bool


def _error(error: DomainError) -> GraphQLError:
    extensions: dict[str, object] = {
        "code": error.code,
        "fieldErrors": [
            {"field": field.field, "code": field.code, "message": field.message}
            for field in error.field_errors
        ],
    }
    if isinstance(error, RecoveryRateLimitError):
        extensions["detailCode"] = "REQUEST_LIMIT"
        extensions["retryAfterSeconds"] = error.retry_after_seconds
    return GraphQLError(error.message, extensions=extensions)


def _request(context: RecoveryContext, email: str) -> AcceptedPayload:
    client = context.http_request.client
    try:
        context.recovery.request_reset(email, client.host if client else "unknown")
    except DomainError as error:
        raise _error(error) from None
    return AcceptedPayload(accepted=True)


@strawberry.type
class RecoveryMutation:
    @strawberry.mutation
    def request_password_reset(
        self, info: Info[RecoveryContext, None], input: RequestPasswordResetInput
    ) -> AcceptedPayload:
        return _request(info.context, input.email)

    @strawberry.mutation
    def resend_reset_otp(
        self, info: Info[RecoveryContext, None], input: ResendResetOtpInput
    ) -> AcceptedPayload:
        return _request(info.context, input.email)

    @strawberry.mutation
    def verify_password_reset_otp(
        self, info: Info[RecoveryContext, None], input: VerifyPasswordResetOtpInput
    ) -> ResetGrant:
        try:
            token = info.context.recovery.verify_otp(input.email, input.otp)
        except DomainError as error:
            raise _error(error) from None
        return ResetGrant(reset_token=token, expires_in_seconds=GRANT_SECONDS)

    @strawberry.mutation
    def reset_password(
        self, info: Info[RecoveryContext, None], input: ResetPasswordInput
    ) -> SuccessPayload:
        try:
            info.context.recovery.reset_password(
                input.reset_token, input.new_password, input.confirm_password
            )
        except DomainError as error:
            raise _error(error) from None
        return SuccessPayload(success=True)
