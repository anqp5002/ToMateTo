"""Internal HTTP API router for the Social service (`GET /internal/blocks/{user_id}`)."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, cast

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from tomateto.service_kit.errors import FORBIDDEN, UNAUTHENTICATED, VALIDATION_FAILED
from tomateto.service_kit.http_principal import lazy_session_factory
from tomateto.service_kit.principal import verify, verify_service_call
from tomateto.services.social.business.block_cache import BlockCache, InMemoryBlockCache
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository

router = APIRouter(prefix="/internal", tags=["internal-social"])


def _resolve_signing_key(request: Request) -> bytes:
    state = getattr(request.app, "state", None)
    configured = getattr(state, "internal_principal_key", None) if state is not None else None
    if isinstance(configured, bytes | bytearray) and configured:
        return bytes(configured)
    if isinstance(configured, str) and configured.strip():
        return configured.strip().encode("utf-8")
    env_raw = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    if env_raw:
        return env_raw.encode("utf-8")
    raise HTTPException(status_code=503, detail="INTERNAL_PRINCIPAL_KEY is not configured.")


def _resolve_block_cache(request: Request) -> BlockCache:
    state = getattr(request.app, "state", None)
    if state is not None:
        existing = getattr(state, "social_block_cache", None)
        if existing is not None:
            return cast(BlockCache, existing)
        created = InMemoryBlockCache()
        state.social_block_cache = created
        return created
    return InMemoryBlockCache()


def _resolve_session_factory(request: Request) -> Callable[[], Session]:
    state = getattr(request.app, "state", None)
    if state is not None:
        for attr in ("social_session_factory", "graphql_session_factory"):
            factory = getattr(state, attr, None)
            if factory is not None:
                return cast(Callable[[], Session], factory)
    return lazy_session_factory(
        request.app,
        state_attr="social_session_factory",
        engine_attr="social_engine",
        schema=os.environ.get("SOCIAL_DB_SCHEMA") or None,
    )


@router.get("/blocks/{user_id}")
def get_internal_blocks(
    user_id: int,
    request: Request,
    x_principal: str | None = Header(default=None, alias="x-principal"),
) -> Any:
    """Return two-way excluded user IDs for `user_id` after verifying `x-principal`."""
    principal = verify(x_principal, _resolve_signing_key(request))
    if principal is None:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    cache = _resolve_block_cache(request)
    cached = cache.get(user_id)
    if cached is not None:
        return {"excludedUserIds": [str(uid) for uid in cached]}

    session = _resolve_session_factory(request)()
    try:
        excluded_ids = BlockRepository(session).list_blocked_user_ids(user_id, two_way=True)
    finally:
        session.close()
    cache.set(user_id, excluded_ids)
    return {"excludedUserIds": [str(uid) for uid in excluded_ids]}


class ViewerPostStatePair(BaseModel):
    """Single `(userId, postId)` lookup request for H4 out-of-order reconciliation."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    user_id: str = Field(alias="userId")
    post_id: str = Field(alias="postId")


class ViewerPostStatesRequest(BaseModel):
    """Batch request for `POST /internal/social/viewer-post-states`."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    pairs: list[ViewerPostStatePair]


@router.post("/social/viewer-post-states")
def post_viewer_post_states(
    payload: ViewerPostStatesRequest,
    request: Request,
    x_principal: str | None = Header(default=None, alias="x-principal"),
) -> Any:
    """Return authoritative `(liked, saved)` states per `(userId, postId)` for H4 (D2)."""
    key = _resolve_signing_key(request)
    request_id = request.headers.get("x-request-id", "")
    service = verify_service_call(
        x_principal,
        request.url.path,
        request_id,
        key,
        allowed_services=frozenset({"discovery", "j1", "taste"}),
    )
    principal = verify(x_principal, key) if service is None else None
    if service is None and principal is None:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    if not (1 <= len(payload.pairs) <= 50):
        return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)

    parsed_pairs: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for pair in payload.pairs:
        try:
            uid = int(pair.user_id.strip())
            pid = int(pair.post_id.strip())
        except ValueError:
            return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)
        if uid <= 0 or pid <= 0 or (uid, pid) in seen:
            return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)
        if principal is not None and principal.user_id != uid:
            return JSONResponse({"code": FORBIDDEN}, status_code=403)
        seen.add((uid, pid))
        parsed_pairs.append((uid, pid))

    by_user: dict[int, list[int]] = {}
    for uid, pid in parsed_pairs:
        by_user.setdefault(uid, []).append(pid)

    session = _resolve_session_factory(request)()
    try:
        likes_repo = LikeRepository(session)
        collections_repo = CollectionRepository(session)
        liked_map: dict[int, set[int]] = {}
        saved_map: dict[int, set[int]] = {}
        for uid, pids in by_user.items():
            liked_map[uid] = likes_repo.liked_by_user(uid, pids)
            saved_map[uid] = collections_repo.saved_by_user(uid, pids)
    finally:
        session.close()

    return {
        "items": [
            {
                "userId": str(uid),
                "postId": str(pid),
                "liked": pid in liked_map[uid],
                "saved": pid in saved_map[uid],
            }
            for uid, pid in parsed_pairs
        ]
    }
