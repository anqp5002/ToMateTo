"""Internal HTTP API for the Discovery service (`GET /internal/trending/posts`)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.errors import (
    CONFLICT,
    FORBIDDEN,
    INTEGRATION_UNAVAILABLE,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
    DomainError,
    ErrorMapper,
    FieldError,
    ValidationError,
)
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.principal import (
    Principal,
    verify,
    verify_guest_read,
    verify_service_call,
)
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.business.taste_analyzer import (
    AnalyzerConflictError,
    AnalyzerTimeoutError,
    AnalyzerUnavailableError,
    AnalyzerValidationError,
    TasteAnalyzerService,
)
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.contracts import BlockLookup

router = APIRouter(tags=["internal-discovery"])


def _resolve_signing_key(request: Request) -> bytes:
    state_key = getattr(request.app.state, "internal_principal_key", None)
    if isinstance(state_key, bytes) and state_key:
        return state_key
    if isinstance(state_key, str) and state_key.strip():
        return state_key.strip().encode("utf-8")
    env_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    if env_key:
        return env_key.encode("utf-8")
    raise HTTPException(status_code=503, detail="INTERNAL_PRINCIPAL_KEY is not configured.")


def _verify_internal_principal(request: Request) -> Principal | None:
    header = request.headers.get("x-principal")
    return verify(header, _resolve_signing_key(request))


def _resolve_session_factory(application: object) -> Callable[[], Session]:
    state = cast(Any, application).state
    factory = getattr(state, "discovery_session_factory", None) or getattr(
        state, "graphql_session_factory", None
    )
    if factory is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise HTTPException(status_code=503, detail="Database is not configured.")
        engine = make_engine(url, schema=os.environ.get("DISCOVERY_DB_SCHEMA") or None)
        state.discovery_engine = engine
        factory = session_factory(engine)
        state.discovery_session_factory = factory
    return cast(Callable[[], Session], factory)


def get_trending_service(request: Request) -> Iterator[TrendingService]:
    """Build a request-scoped `TrendingService` (overrideable in tests)."""
    state = request.app.state
    preconfigured = getattr(state, "discovery_trending_service", None)
    if isinstance(preconfigured, TrendingService):
        yield preconfigured
        return

    config = getattr(state, "assistant_config", None)
    tags_enabled = config.tags_enabled if isinstance(config, AssistantConfig) else False
    factory = _resolve_session_factory(request.app)
    session = factory()
    try:
        yield TrendingService(session, tags_enabled=tags_enabled)
    finally:
        session.close()


def _parse_run_id(raw: str | None) -> int | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = int(raw.strip())
    except ValueError:
        raise ValidationError(
            "runId không hợp lệ.",
            field_errors=(FieldError("runId", "INVALID_VALUE", "runId không hợp lệ."),),
        ) from None
    if parsed <= 0:
        raise ValidationError(
            "runId không hợp lệ.",
            field_errors=(FieldError("runId", "INVALID_VALUE", "runId không hợp lệ."),),
        )
    return parsed


def _excluded_users(request: Request, viewer_id: int) -> frozenset[int]:
    lookup = getattr(request.app.state, "discovery_block_lookup", None)
    if lookup is None:
        return frozenset()
    return cast(BlockLookup, lookup).for_viewer(viewer_id)


@router.get("/internal/trending/posts")
def get_trending_posts(
    request: Request,
    trending_service: Annotated[TrendingService, Depends(get_trending_service)],
    run_id: Annotated[str | None, Query(alias="runId")] = None,
    after: Annotated[str | None, Query()] = None,
    first: Annotated[int, Query()] = 10,
) -> JSONResponse:
    """Return paginated trending post IDs and scores for Content feed assembly."""
    principal = _verify_internal_principal(request)
    if principal is None and not verify_guest_read(
        request.headers.get("x-principal"),
        request.url.path + ("?" + request.url.query if request.url.query else ""),
        request.headers.get("x-request-id", ""),
        _resolve_signing_key(request),
    ):
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)
    viewer_id = principal.user_id if principal else None

    mapper = ErrorMapper()
    try:
        parsed_run_id = _parse_run_id(run_id)
        page = PageRequest.from_input(first, after.strip() if after and after.strip() else None)
        excluded = _excluded_users(request, viewer_id) if viewer_id else frozenset()
        result = trending_service.list_trending_posts(
            parsed_run_id,
            page,
            viewer_id,
            excluded_user_ids=excluded,
        )
    except DomainError as error:
        message, extensions = mapper.to_safe_error(error)
        return JSONResponse(
            {"message": message, **extensions},
            status_code=mapper.to_http_status(error),
        )

    return JSONResponse(
        {
            "runId": str(result.run_id) if result.run_id is not None else None,
            "items": [
                {"postId": str(item.post_id), "score": str(item.score)}
                for item in result.page.items
            ],
            "endCursor": result.page.next_cursor,
            "hasNextPage": result.page.has_next,
        },
        status_code=200,
    )


def _resolve_analyzer(request: Request) -> TasteAnalyzerService:
    existing = getattr(request.app.state, "taste_analyzer_service", None)
    if isinstance(existing, TasteAnalyzerService):
        return existing
    created = TasteAnalyzerService.from_env()
    request.app.state.taste_analyzer_service = created
    return created


@router.post("/internal/v2/taste/analyze")
async def post_taste_analyze_v2(request: Request) -> JSONResponse:
    """D3 internal taste analyzer endpoint (`schemaVersion=2`, private service auth only)."""
    key = _resolve_signing_key(request)
    header = request.headers.get("x-principal")
    req_id = request.headers.get("x-request-id", "")
    service = verify_service_call(
        header,
        request.url.path,
        req_id,
        key,
        allowed_services=frozenset({"discovery", "j1", "taste"}),
    )
    if service is None:
        if verify(header, key) is not None:
            return JSONResponse({"code": FORBIDDEN}, status_code=403)
        return JSONResponse({"code": UNAUTHENTICATED}, status_code=401)

    raw_bytes = await request.body()
    if len(raw_bytes) > 16_384:
        return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"code": VALIDATION_FAILED}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)

    analyzer = _resolve_analyzer(request)
    try:
        result = analyzer.analyze(body)
    except AnalyzerValidationError:
        return JSONResponse({"code": VALIDATION_FAILED}, status_code=422)
    except AnalyzerConflictError:
        return JSONResponse({"code": CONFLICT}, status_code=409)
    except AnalyzerTimeoutError:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=504)
    except AnalyzerUnavailableError:
        return JSONResponse({"code": INTEGRATION_UNAVAILABLE}, status_code=503)

    return JSONResponse(result, status_code=200)
