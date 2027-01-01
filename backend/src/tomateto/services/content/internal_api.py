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
from tomateto.service_kit.errors import (
    FORBIDDEN,
    INTEGRATION_UNAVAILABLE,
    NOT_FOUND,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from tomateto.service_kit.principal import (
    Principal,
    verify,
    verify_guest_post,
    verify_service_call,
)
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
from tomateto.services.content.domain.records import (
    compute_recipe_version,
    normalize_recipe_lines,
)

router = APIRouter(tags=["internal-content"])


class ConsumeMediaRequest(BaseModel):
    """Request payload for `POST /internal/media/consume`."""

    model_config = ConfigDict(populate_by_name=True)
    upload_id: str = Field(alias="uploadId")
    owner_id: str | int = Field(alias="ownerId")
    purpose: str


class PostIdsBatchRequest(BaseModel):
    """Request payload for `POST /internal/posts/visibility-batch`."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    post_ids: list[Any] = Field(alias="postIds")


class TasteSourcesRequest(BaseModel):
    """Request payload for `POST /internal/posts/taste-sources`."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    post_ids: list[Any] = Field(alias="postIds")
    purpose: str | None = None


def _parse_unique_post_ids(raw_ids: list[Any]) -> list[int] | None:
    if not (1 <= len(raw_ids) <= 50):
        return None
    parsed: list[int] = []
    seen: set[int] = set()
    for item in raw_ids:
        if not isinstance(item, str) or not item.strip():
            return None
        try:
            pid = int(item.strip())
        except ValueError:
            return None
        if not (1 <= pid <= MAX_BIGINT) or pid in seen:
            return None
        seen.add(pid)
        parsed.append(pid)
    return parsed


def _deactivated_author_ids(request: Request, author_ids: set[int]) -> set[int]:
    if not author_ids:
        return set()
    lookup = getattr(request.app.state, "deactivated_user_lookup", None)
    if callable(lookup):
        return {int(uid) for uid in lookup(author_ids)}
    static_set = getattr(request.app.state, "deactivated_user_ids", None)
    if isinstance(static_set, set | frozenset):
        return {int(uid) for uid in static_set if int(uid) in author_ids}
    return set()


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


def _resolve_batch_auth(
    request: Request, *, allow_service: bool = False
) -> tuple[bool, int | None, bool]:
    """Return `(ok, viewer_id, is_service)` from signed `x-principal` (no client ID trust)."""
    key = _resolve_signing_key(request)
    header = request.headers.get("x-principal")
    principal = verify(header, key)
    if principal is not None:
        return True, principal.user_id, False
    request_id = request.headers.get("x-request-id", "")
    target = request.url.path
    if allow_service:
        service = verify_service_call(
            header,
            target,
            request_id,
            key,
            allowed_services=frozenset({"discovery", "j1", "taste"}),
        )
        if service is not None:
            return True, None, True
    if verify_guest_post(header, target, request_id, key):
        return True, None, False
    return False, None, False


def _filter_visible_posts(
    request: Request,
    session: Session,
    post_ids: list[int],
    viewer_id: int | None,
) -> tuple[list[int] | None, set[int]]:
    """Return `(excluded_user_ids, deactivated_ids)` or `(None, set())` on ACL failure."""
    excluded: set[int] = set()
    if viewer_id is not None:
        block_lookup = _resolve_block_lookup(request, session)
        if block_lookup is not None:
            try:
                excluded.update(block_lookup.for_viewer(viewer_id))
            except Exception:
                return None, set()
    return sorted(excluded), set()


@router.post("/internal/posts/visibility-batch")
def post_visibility_batch(
    payload: PostIdsBatchRequest,
    request: Request,
    session: Annotated[Session, Depends(get_content_session)],
) -> JSONResponse:
    """Batch-check post visibility and return current `contentRevision` (D2)."""
    ok, viewer_id, _ = _resolve_batch_auth(request, allow_service=False)
    if not ok:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    post_ids = _parse_unique_post_ids(payload.post_ids)
    if post_ids is None:
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"},
            status_code=422,
        )

    excluded_list, _ = _filter_visible_posts(request, session, post_ids, viewer_id)
    if excluded_list is None:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=503)
    excluded = set(excluded_list)

    records = PostRepository(session).find_many_by_ids(post_ids)
    author_ids = {rec.user_id for rec in records.values()}
    try:
        deactivated = _deactivated_author_ids(request, author_ids)
    except Exception:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=503)

    items: list[dict[str, object]] = []
    for pid in post_ids:
        rec = records.get(pid)
        if rec is None or rec.is_hidden:
            continue
        if rec.user_id in deactivated or rec.user_id in excluded:
            continue
        items.append({"postId": str(rec.id), "contentRevision": int(rec.content_revision)})

    return JSONResponse({"items": items}, status_code=200)


@router.post("/internal/posts/taste-sources")
def post_taste_sources(
    payload: TasteSourcesRequest,
    request: Request,
    session: Annotated[Session, Depends(get_content_session)],
) -> JSONResponse:
    """Return authorized taste source fields & recipeVersion for J1 or B9 (D2, zero PII)."""
    if payload.purpose is not None and payload.purpose not in {"J1", "B9"}:
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"},
            status_code=422,
        )

    ok, viewer_id, is_service = _resolve_batch_auth(request, allow_service=True)
    if not ok:
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    # Infer purpose when omitted: service caller -> J1, authenticated user -> B9.
    purpose = payload.purpose
    if purpose is None:
        if is_service:
            purpose = "J1"
        elif viewer_id is not None:
            purpose = "B9"
        else:
            return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    if purpose == "J1":
        if not is_service:
            if viewer_id is not None:
                return JSONResponse({"code": FORBIDDEN}, status_code=403)
            return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)
    else:  # purpose == "B9"
        if is_service:
            return JSONResponse({"code": FORBIDDEN}, status_code=403)
        if viewer_id is None:
            return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    post_ids = _parse_unique_post_ids(payload.post_ids)
    if post_ids is None:
        return JSONResponse(
            {"code": VALIDATION_FAILED, "detailCode": "INVALID_VALUE"},
            status_code=422,
        )

    excluded_list, _ = _filter_visible_posts(request, session, post_ids, viewer_id)
    if excluded_list is None:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=503)
    excluded = set(excluded_list)

    sources = PostRepository(session).find_taste_sources(post_ids)
    author_ids = {rec.user_id for rec, _ in sources.values()}
    try:
        deactivated = _deactivated_author_ids(request, author_ids)
    except Exception:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=503)

    items: list[dict[str, object]] = []
    for pid in post_ids:
        entry = sources.get(pid)
        if entry is None:
            continue
        rec, dish_name = entry
        if rec.is_hidden or rec.user_id in deactivated or rec.user_id in excluded:
            continue
        norm_ingredients = normalize_recipe_lines(rec.recipe_ingredients)
        norm_instructions = normalize_recipe_lines(rec.recipe_steps)
        recipe_version = compute_recipe_version(
            rec.id, rec.content_revision, norm_ingredients, norm_instructions
        )
        recipe_obj: dict[str, list[str]] | None = None
        if recipe_version is not None:
            recipe_obj = {
                "ingredients": norm_ingredients,
                "instructions": norm_instructions,
            }
        items.append(
            {
                "postId": str(rec.id),
                "contentRevision": int(rec.content_revision),
                "dishId": str(rec.dish_id),
                "dishName": dish_name,
                "restaurantId": str(rec.restaurant_id) if rec.restaurant_id is not None else None,
                "caption": rec.caption,
                "feeling": rec.feeling,
                "priceRange": rec.price_range,
                "recipeVersion": recipe_version,
                "recipe": recipe_obj,
            }
        )

    return JSONResponse({"items": items}, status_code=200)
