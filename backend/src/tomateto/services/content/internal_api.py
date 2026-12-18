"""Internal HTTP API for the Content service."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.errors import NOT_FOUND, UNAUTHENTICATED, VALIDATION_FAILED
from tomateto.service_kit.principal import Principal, verify
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.content.business.contracts import MAX_BIGINT
from tomateto.services.content.contracts import BlockLookup
from tomateto.services.content.dataaccess.media_upload_repo import (
    MediaUploadRepository,
    UploadRejectedError,
)
from tomateto.services.content.dataaccess.post_repo import PostRepository
from tomateto.services.content.dataaccess.profile_media_grants_repo import (
    ProfileMediaGrantsRepository,
)

router = APIRouter(tags=["internal-content"])


class ConsumeMediaRequest(BaseModel):
    """Request payload for `POST /internal/media/consume`."""

    model_config = ConfigDict(populate_by_name=True)
    upload_id: str = Field(alias="uploadId")
    owner_id: str | int = Field(alias="ownerId")
    purpose: str


def _resolve_signing_key(request: Request) -> bytes:
    configured = getattr(request.app.state, "internal_principal_key", None)
    if isinstance(configured, bytes) and configured:
        return configured
    if isinstance(configured, str) and configured:
        return configured.encode("utf-8")
    env_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    if env_key:
        return env_key.encode("utf-8")
    raise HTTPException(status_code=503, detail="INTERNAL_PRINCIPAL_KEY is not configured.")


def _authenticate_internal(request: Request) -> Principal | None:
    return verify(request.headers.get("x-principal"), _resolve_signing_key(request))


def _resolve_session_factory(application: object) -> Callable[[], Session]:
    state = cast(Any, application).state
    factory = getattr(state, "content_session_factory", None) or getattr(
        state, "graphql_session_factory", None
    )
    if factory is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise HTTPException(status_code=503, detail="Database is not configured.")
        engine = make_engine(url, schema=os.environ.get("CONTENT_DB_SCHEMA") or None)
        state.content_engine = engine
        factory = session_factory(engine)
        state.content_session_factory = factory
    return cast(Callable[[], Session], factory)


def get_content_session(request: Request) -> Iterator[Session]:
    """Yield a request-scoped SQLAlchemy `Session` (overrideable in tests)."""
    factory = _resolve_session_factory(request.app)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def _resolve_clock(request: Request) -> Clock:
    state = request.app.state
    clock = getattr(state, "content_clock", None) or getattr(state, "graphql_clock", None)
    if clock is not None and hasattr(clock, "now"):
        return cast(Clock, clock)
    return Clock()


def _resolve_block_lookup(request: Request, session: Session) -> BlockLookup | None:
    state = request.app.state
    factory = getattr(state, "media_block_lookup_for", None)
    if callable(factory):
        return cast(BlockLookup, factory(session))
    candidate = getattr(state, "block_lookup", None)
    if candidate is not None:
        return cast(BlockLookup, candidate)
    return None


@router.get("/internal/posts/{post_id}/visible")
def get_post_visibility(
    post_id: int,
    request: Request,
    session: Annotated[Session, Depends(get_content_session)],
    viewer: Annotated[str | None, Query()] = None,
) -> JSONResponse:
    """Return whether `post_id` is visible to `viewer`, or 404 when missing."""
    if _authenticate_internal(request) is None:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    viewer_id: int | None = None
    if viewer is not None and viewer != "":
        try:
            parsed_viewer = int(viewer)
        except ValueError:
            return JSONResponse(
                {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"}, status_code=422
            )
        if not (1 <= parsed_viewer <= MAX_BIGINT):
            return JSONResponse(
                {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"}, status_code=422
            )
        viewer_id = parsed_viewer

    if not (1 <= post_id <= MAX_BIGINT):
        return JSONResponse({"code": NOT_FOUND}, status_code=404)

    record = PostRepository(session).find_by_id(post_id)
    if record is None:
        return JSONResponse({"code": NOT_FOUND}, status_code=404)

    visible = not record.is_hidden
    if visible and viewer_id is not None:
        block_lookup = _resolve_block_lookup(request, session)
        if block_lookup is not None and record.user_id in block_lookup.for_viewer(viewer_id):
            visible = False

    return JSONResponse(
        {"visible": visible, "authorId": str(record.user_id)},
        status_code=200,
    )


@router.post("/internal/media/consume")
def consume_media(
    payload: ConsumeMediaRequest,
    request: Request,
    session: Annotated[Session, Depends(get_content_session)],
) -> JSONResponse:
    """Consume a PENDING media upload for an owner and purpose (AVATAR/COVER)."""
    if _authenticate_internal(request) is None:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    try:
        upload_id = UUID(payload.upload_id)
    except ValueError:
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "IMAGE_INVALID"}, status_code=422
        )

    try:
        owner_id = int(payload.owner_id)
    except (TypeError, ValueError):
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"}, status_code=422
        )
    if not (1 <= owner_id <= MAX_BIGINT):
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"}, status_code=422
        )

    if payload.purpose not in {"AVATAR", "COVER"}:
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "IMAGE_PURPOSE"}, status_code=422
        )

    clock = _resolve_clock(request)
    now = clock.now()

    def write() -> tuple[UUID, str]:
        asset = MediaUploadRepository(session).consume(upload_id, owner_id, payload.purpose, now)
        ProfileMediaGrantsRepository(session).ensure_consumed_grant(
            media_id=asset.id,
            user_id=owner_id,
            purpose=payload.purpose,
            updated_at=now,
        )
        return asset.id, asset.url

    try:
        media_id, url = TransactionManager(session).run(write)
    except UploadRejectedError as error:
        detail_code = {
            "EXPIRED": "IMAGE_EXPIRED",
            "PURPOSE": "IMAGE_PURPOSE",
        }.get(str(error), "IMAGE_INVALID")
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": detail_code},
            status_code=422,
        )

    return JSONResponse({"mediaId": str(media_id), "url": url}, status_code=200)
