"""Router-to-Identity token verification contract."""

from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from tomateto._stubs.errors import AuthorizationError
from tomateto.services.identity.scope import build_identity_service

router = APIRouter()


class VerifyTokenInput(BaseModel):
    token: str


class VerifiedPrincipal(BaseModel):
    user_id: str = Field(serialization_alias="userId")
    jti: UUID
    version: int


@router.post("/internal/auth/verify", response_model=VerifiedPrincipal)
def verify_token(payload: VerifyTokenInput, request: Request) -> VerifiedPrincipal | JSONResponse:
    if not 1 <= len(payload.token) <= 8192:
        return JSONResponse({"code": "UNAUTHENTICATED"}, status_code=401)
    state = request.app.state
    factory: Callable[[], Session] = state.graphql_session_factory
    with factory() as session:
        service = build_identity_service(session, state.identity_config, state.graphql_clock)
        try:
            principal = service.verify_session(payload.token)
        except AuthorizationError:
            return JSONResponse({"code": "UNAUTHENTICATED"}, status_code=401)
        return VerifiedPrincipal(
            user_id=str(principal.user_id), jti=principal.jti, version=principal.version
        )
