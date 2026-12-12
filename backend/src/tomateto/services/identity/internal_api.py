"""Internal HTTP API for the Identity service (`POST /internal/auth/verify`)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository

router = APIRouter(tags=["internal-identity"])


class VerifyTokenRequest(BaseModel):
    """Request payload for `POST /internal/auth/verify`."""

    token: str


def _resolve_session_factory(application: object) -> Callable[[], Session]:
    state = cast(Any, application).state
    factory = getattr(state, "identity_session_factory", None) or getattr(
        state, "graphql_session_factory", None
    )
    if factory is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise HTTPException(status_code=503, detail="Database is not configured.")
        engine = make_engine(url)
        state.identity_engine = engine
        factory = session_factory(engine)
        state.identity_session_factory = factory
    return cast(Callable[[], Session], factory)


def get_identity_service(request: Request) -> Iterator[IdentityService]:
    """Build a request-scoped `IdentityService` (overrideable in tests)."""
    state = request.app.state
    preconfigured = getattr(state, "identity_service", None)
    if isinstance(preconfigured, IdentityService):
        yield preconfigured
        return

    factory = _resolve_session_factory(request.app)
    config = getattr(state, "identity_config", None)
    if not isinstance(config, IdentityConfig):
        config = IdentityConfig.from_env()
    clock = getattr(state, "identity_clock", None) or getattr(state, "graphql_clock", None)
    if not isinstance(clock, Clock):
        clock = Clock()

    session = factory()
    try:
        yield IdentityService(
            AccountRepository(session),
            SessionRepository(session),
            SessionTokenService(config, clock),
        )
    finally:
        session.close()


@router.post("/internal/auth/verify")
def verify_auth_token(
    payload: VerifyTokenRequest,
    identity_service: Annotated[IdentityService, Depends(get_identity_service)],
) -> JSONResponse:
    """Verify a bearer session token for internal callers (no `x-principal` required)."""
    try:
        principal = identity_service.verify_session(payload.token)
    except AuthorizationError:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)
    return JSONResponse(
        {
            "userId": str(principal.user_id),
            "jti": str(principal.jti),
            "version": principal.version,
        },
        status_code=200,
    )
