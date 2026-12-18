"""GraphQL inputs and resolvers for UC-03."""

import strawberry
from fastapi import Request
from strawberry.types import Info

from tomateto.service_kit.common_types import SuccessPayload
from tomateto.service_kit.errors import DomainError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.identity.auth import graphql_error, session_from_context
from tomateto.services.identity.business.password_recovery_service import (
    GRANT_SECONDS,
    PasswordRecoveryService,
)


def _service(context: RequestContext) -> PasswordRecoveryService:
    request, tasks = context.request, context.background_tasks
    if not isinstance(request, Request) or tasks is None:
        raise RuntimeError("Recovery requires an HTTP request context.")
    state = request.app.state
    cache = getattr(state, "identity_auth_cache", None)
    return PasswordRecoveryService(
        session_from_context(context),
        state.identity_config,
        context.clock,
        state.recovery_email,
        state.recovery_limiter,
        tasks.add_task,
        state.password_blocklist,
        on_version_changed=cache.write_token_version if cache is not None else None,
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


def _request(context: RequestContext, email: str) -> AcceptedPayload:
    client = context.request.client if context.request is not None else None
    try:
        _service(context).request_reset(email, client.host if client else "unknown")
    except DomainError as error:
        raise graphql_error(error) from None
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
            raise graphql_error(error) from None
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
            raise graphql_error(error) from None
        return SuccessPayload(success=True)
