"""Standalone FastAPI application for the Content microservice."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import UUID

import redis
import strawberry
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from strawberry.fastapi import GraphQLRouter

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.http_principal import (
    NullSessionVerifier,
    SubgraphSchema,
    build_principal_context,
    extract_request_id,
    install_service_http_handlers,
    lazy_session_factory,
    optional_http_principal,
    resolve_internal_principal_key,
)
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.principal import TEST_KEY, Principal
from tomateto.service_kit.principal import ContentPrincipal as LegacyContentPrincipal
from tomateto.services.content.business.contracts import ContentWritePolicy, invalid
from tomateto.services.content.business.media_service import MediaService
from tomateto.services.content.contracts import BlockLookup
from tomateto.services.content.dataaccess.models import MediaAsset
from tomateto.services.content.federation import (
    ContentFederationMutation,
    ContentFederationQuery,
    Post,
)
from tomateto.services.content.integration.internal_clients import InternalTrendingLookup
from tomateto.services.content.integration.media_storage import MAX_UPLOAD_BYTES, LocalMediaStorage
from tomateto.services.content.internal_api import router as content_internal_router


@dataclass
class _ContentScope:
    session: Session
    session_verifier: SessionVerifier


class InternalBlockLookup:
    """`BlockLookup` reading optional Redis cache `blocks:{userId}` then Social internal API."""

    def __init__(
        self,
        client: InternalClient,
        *,
        ctx: RequestContext,
        redis_client: redis.Redis | None = None,
    ) -> None:
        self._client = client
        self._ctx = ctx
        self._redis = redis_client

    def for_viewer(self, viewer_id: int) -> frozenset[int]:
        if self._redis is not None:
            cached = self._read_cache(viewer_id)
            if cached is not None:
                return cached
        payload = self._client.get(f"/internal/blocks/{viewer_id}", ctx=self._ctx)
        raw_ids = payload.get("excludedUserIds") or []
        return frozenset(int(uid) for uid in raw_ids)

    def _read_cache(self, viewer_id: int) -> frozenset[int] | None:
        assert_client = self._redis
        if assert_client is None:
            return None
        try:
            raw = assert_client.get(f"blocks:{viewer_id}")
        except redis.RedisError:
            return None
        if raw is None:
            return None
        text_val = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        try:
            parsed = json.loads(text_val)
        except ValueError:
            return None
        if not isinstance(parsed, list):
            return None
        return frozenset(int(item) for item in parsed)


def _session_factory(application: FastAPI) -> Callable[[], Session]:
    return lazy_session_factory(
        application,
        state_attr="content_session_factory",
        engine_attr="content_engine",
        schema=os.environ.get("CONTENT_DB_SCHEMA") or None,
    )


def _content_schema() -> strawberry.Schema:
    return SubgraphSchema(
        query=ContentFederationQuery,
        mutation=ContentFederationMutation,
        types=[Post],
        enable_federation_2=True,
    )


def _resolve_social_client(application: FastAPI, signing_key: bytes) -> InternalClient | None:
    configured = getattr(application.state, "social_internal_client", None)
    if configured is not None:
        return cast(InternalClient, configured)
    base_url = os.environ.get("SOCIAL_SERVICE_URL", "").strip()
    if not base_url:
        return None
    client = InternalClient(base_url, timeout_s=0.3, signing_key=signing_key)
    application.state.social_internal_client = client
    return client


def _resolve_discovery_client(application: FastAPI, signing_key: bytes) -> InternalClient | None:
    configured = getattr(application.state, "discovery_internal_client", None)
    if configured is not None:
        return cast(InternalClient, configured)
    base_url = os.environ.get("DISCOVERY_SERVICE_URL", "").strip()
    if not base_url:
        return None
    client = InternalClient(base_url, timeout_s=0.3, signing_key=signing_key)
    application.state.discovery_internal_client = client
    return client


def _resolve_excluded_users_for_media(
    request: Request,
    session: Session,
    viewer: Principal | None,
) -> list[int]:
    if viewer is None:
        return []
    state = request.app.state
    factory = getattr(state, "media_block_lookup_for", None)
    lookup: BlockLookup | None = None
    if callable(factory):
        lookup = cast(BlockLookup, factory(session))
    else:
        direct = getattr(state, "block_lookup", None)
        if direct is not None:
            lookup = cast(BlockLookup, direct)
        else:
            block_factory = getattr(state, "block_lookup_for", None)
            if callable(block_factory):
                ctx = RequestContext(
                    principal=viewer,
                    scope=_ContentScope(session=session, session_verifier=NullSessionVerifier()),
                    clock=cast(Clock, state.content_clock),
                    request_id=extract_request_id(request),
                )
                lookup = cast(BlockLookup, block_factory(ctx))
    if lookup is None:
        return []
    return list(lookup.for_viewer(viewer.user_id))


def create_app(
    *,
    session_factory: Callable[[], Session] | None = None,
    internal_principal_key: bytes | None = None,
    social_client: InternalClient | None = None,
    discovery_client: InternalClient | None = None,
    media_storage: LocalMediaStorage | None = None,
    clock: Clock | None = None,
    redis_client: redis.Redis | None = None,
) -> FastAPI:
    """Create the standalone Content microservice FastAPI application."""
    application = FastAPI(title="ToMateTo Content Service", version="0.1.0")
    install_service_http_handlers(application, graphql_path="/graphql", media_prefix="/media/")

    resolved_key = internal_principal_key or resolve_internal_principal_key() or TEST_KEY
    active_clock = clock or Clock()
    active_storage = media_storage or LocalMediaStorage(
        Path(os.environ.get("MEDIA_ROOT", "uploads/media"))
    )

    application.state.internal_principal_key = resolved_key
    application.state.content_clock = active_clock
    application.state.graphql_clock = active_clock
    application.state.content_write_policy = ContentWritePolicy()
    application.state.media_storage = active_storage
    application.state.upload_guard = None

    if session_factory is not None:
        application.state.content_session_factory = session_factory
        application.state.graphql_session_factory = session_factory

    if redis_client is not None:
        application.state.redis_client = redis_client
    elif os.environ.get("REDIS_URL", "").strip():
        application.state.redis_client = redis.Redis.from_url(
            os.environ["REDIS_URL"].strip(), decode_responses=True
        )

    if social_client is not None:
        application.state.social_internal_client = social_client
    if discovery_client is not None:
        application.state.discovery_internal_client = discovery_client

    def _block_lookup_factory(ctx: RequestContext) -> BlockLookup | None:
        client = _resolve_social_client(application, resolved_key)
        if client is None:
            return None
        return InternalBlockLookup(
            client,
            ctx=ctx,
            redis_client=getattr(application.state, "redis_client", None),
        )

    def _trending_lookup_factory(ctx: RequestContext) -> InternalTrendingLookup | None:
        client = _resolve_discovery_client(application, resolved_key)
        if client is None:
            return None
        return InternalTrendingLookup(client, ctx=ctx)

    application.state.block_lookup_for = _block_lookup_factory
    application.state.trending_lookup_for = _trending_lookup_factory

    @application.get("/health")
    def health() -> dict[str, str]:
        """Health probe without touching the database."""
        return {"status": "ok", "service": "content"}

    @application.post("/media/uploads")
    async def upload_media(request: Request) -> JSONResponse:
        state = request.app.state
        sf = _session_factory(application)

        def authenticate() -> LegacyContentPrincipal | None:
            viewer = optional_http_principal(request, key=resolved_key)
            legacy_viewer = (
                None
                if viewer is None
                else LegacyContentPrincipal(
                    user_id=viewer.user_id,
                    jti=str(viewer.jti),
                    token_version=viewer.version,
                )
            )
            owner = state.content_write_policy.authorize_write(legacy_viewer, "uploadMedia")
            if state.upload_guard:
                state.upload_guard(owner)
            return legacy_viewer

        viewer = await run_in_threadpool(authenticate)
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise DomainError("UNSUPPORTED_MEDIA_TYPE")
        async with request.form(max_files=1, max_fields=1) as form:
            file, purpose = form.get("file"), form.get("purpose")
            if not isinstance(file, UploadFile) or not isinstance(purpose, str):
                raise invalid("file")
            content = await file.read(MAX_UPLOAD_BYTES + 1)

        def write() -> JSONResponse:
            with sf() as session:
                asset = MediaService(
                    session, state.media_storage, state.content_write_policy, state.content_clock
                ).upload(viewer, purpose, content)
                return JSONResponse(
                    {
                        "uploadId": str(asset.id),
                        "url": asset.url,
                        "purpose": asset.purpose,
                        "width": asset.width,
                        "height": asset.height,
                        "expiresAt": asset.expires_at.isoformat(),
                    },
                    status_code=201,
                )

        return await run_in_threadpool(write)

    @application.get("/media/{asset_id}")
    def get_media(asset_id: UUID, request: Request) -> FileResponse:
        sf = _session_factory(application)
        with sf() as session:
            viewer = optional_http_principal(request, key=resolved_key)
            viewer_id = viewer.user_id if viewer else None
            asset = session.execute(
                select(MediaAsset.__table__).where(MediaAsset.__table__.c.id == asset_id)
            )
            row = asset.mappings().first()
            if row is None or row["state"] not in {"PENDING", "ATTACHED"}:
                raise DomainError("NOT_AVAILABLE")
            permitted = row["owner_id"] == viewer_id
            if not permitted and row["state"] == "ATTACHED":
                excluded = _resolve_excluded_users_for_media(request, session, viewer)
                permitted = bool(
                    session.execute(
                        text(
                            """
                            SELECT EXISTS(
                                SELECT 1 FROM post_images pi JOIN posts p ON p.id = pi.post_id
                                WHERE pi.media_id = :asset
                                  AND NOT p.is_hidden
                                  AND NOT (p.user_id = ANY(CAST(:excluded AS bigint[])))
                            )
                            OR EXISTS(
                                SELECT 1 FROM profile_media_grants g
                                WHERE g.media_id = :asset
                                  AND g.is_public = true
                                  AND NOT (g.user_id = ANY(CAST(:excluded AS bigint[])))
                            )
                            """
                        ),
                        {"asset": asset_id, "excluded": excluded},
                    ).scalar_one()
                )
            if not permitted:
                raise DomainError("NOT_AVAILABLE")
            try:
                path = request.app.state.media_storage.path(row["storage_key"])
            except ValueError:
                raise DomainError("NOT_AVAILABLE") from None
            if not path.is_file():
                raise DomainError("NOT_AVAILABLE")
            return FileResponse(
                path,
                media_type=row["mime_type"],
                headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
            )

    def _graphql_context(request: Request) -> Iterator[RequestContext]:
        session = _session_factory(application)()
        try:
            scope = _ContentScope(session=session, session_verifier=NullSessionVerifier())
            yield build_principal_context(request, scope, clock=active_clock, key=resolved_key)
        finally:
            session.close()

    application.include_router(content_internal_router)
    application.include_router(
        GraphQLRouter(_content_schema(), context_getter=_graphql_context),
        prefix="/graphql",
    )
    return application


app = create_app()

__all__ = ["InternalBlockLookup", "app", "create_app"]
