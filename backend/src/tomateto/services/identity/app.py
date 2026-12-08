"""Standalone Identity for Sprint A checks against the existing account schema."""

import os
import secrets
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

from fastapi import FastAPI, Request
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter

from tomateto._stubs.clock import Clock
from tomateto._stubs.db import make_engine, session_factory
from tomateto.integration.recovery_email import SmtpRecoveryEmail
from tomateto.presentation.graphql.context import ContextFactory, RequestContext, SessionVerifier
from tomateto.services.identity import internal_api
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.device_login_limit import DeviceLoginLimit
from tomateto.services.identity.business.password_policy import PasswordBlocklist, PasswordPolicy
from tomateto.services.identity.business.recovery_rate_limit import RecoveryRateLimit
from tomateto.services.identity.events import PublishIdentityEvent, publish
from tomateto.services.identity.graphql_parts import schema
from tomateto.services.identity.scope import build_identity_service


@dataclass(frozen=True)
class _Scope:
    session: Session
    session_verifier: SessionVerifier


def request_context(request: Request) -> Iterator[RequestContext]:
    state = request.app.state
    clock = cast(Clock, state.graphql_clock)
    with state.graphql_session_factory() as session:
        verifier = build_identity_service(session, state.identity_config, clock)
        context = ContextFactory(clock).build_lenient(request, _Scope(session, verifier))
        session.rollback()
        yield context


def create_app(publish_event: PublishIdentityEvent = publish) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        config = IdentityConfig.from_env()
        state = application.state
        engine = make_engine(os.environ["DATABASE_URL"])
        state.identity_config = config
        state.graphql_clock = Clock()
        state.graphql_session_factory = session_factory(engine)
        state.identity_publish_event = publish_event
        state.identity_media = None
        state.dummy_hash = PasswordPolicy().hash(secrets.token_urlsafe(32))
        state.recovery_email = SmtpRecoveryEmail.from_env()
        state.password_blocklist = PasswordBlocklist.from_file(os.getenv("PASSWORD_BLOCKLIST_FILE"))
        state.login_limiter = RecoveryRateLimit(config.otp_pepper, 5, 300, 30)
        state.device_login_limit = DeviceLoginLimit(config.otp_pepper)
        state.registration_limiter = RecoveryRateLimit(config.otp_pepper, 3, 3600, 30)
        state.registration_username_limiter = RecoveryRateLimit(config.otp_pepper, 60, 60)
        state.recovery_limiter = RecoveryRateLimit(
            config.otp_pepper,
            limit=int(os.getenv("RECOVERY_SEND_LIMIT", "3")),
            window_seconds=int(os.getenv("RECOVERY_SEND_WINDOW_SECONDS", "3600")),
        )
        try:
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="ToMateTo Identity", lifespan=lifespan)
    application.include_router(internal_api.router)
    application.include_router(
        GraphQLRouter(schema, context_getter=request_context), prefix="/graphql"
    )
    return application


app = create_app()
