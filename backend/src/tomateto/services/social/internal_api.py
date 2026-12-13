"""Internal HTTP API router for the Social service (`GET /internal/blocks/{user_id}`)."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, cast

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from tomateto.service_kit.db import make_engine, resolve_database_url, session_factory
from tomateto.service_kit.errors import UNAUTHENTICATED
from tomateto.service_kit.principal import verify
from tomateto.services.social.business.block_cache import BlockCache, InMemoryBlockCache
from tomateto.services.social.dataaccess.block_repository import BlockRepository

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
        url = resolve_database_url()
        if not url:
            raise HTTPException(status_code=503, detail="Cơ sở dữ liệu chưa được cấu hình.")
        engine = make_engine(url)
        factory = session_factory(engine)
        state.social_session_factory = factory
        return factory
    url = resolve_database_url()
    if not url:
        raise HTTPException(status_code=503, detail="Cơ sở dữ liệu chưa được cấu hình.")
    return session_factory(make_engine(url))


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
