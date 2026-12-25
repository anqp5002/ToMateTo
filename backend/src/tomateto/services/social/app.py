"""Standalone FastAPI application for the Social microservice."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import cast

import redis
from fastapi import FastAPI, Request
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import NotFoundError
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.http_principal import (
    NullSessionVerifier,
    build_principal_context,
    install_service_http_handlers,
    lazy_session_factory,
    resolve_internal_principal_key,
)
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.principal import TEST_KEY
from tomateto.services.social.business.block_cache import (
    BlockCache,
    InMemoryBlockCache,
    RedisBlockCache,
)
from tomateto.services.social.contracts import VisiblePost
from tomateto.services.social.federation import schema as social_federation_schema
from tomateto.services.social.internal_api import router as social_internal_router
from tomateto.services.social.profile_lookup import IdentityProfiles


@dataclass
class _SocialScope:
    session: Session
    session_verifier: SessionVerifier
    block_cache: BlockCache


class InternalPostVisibility:
    """`PostVisibility` adapter calling Content's `GET /internal/posts/{id}/visible`."""

    def __init__(self, client: InternalClient, *, ctx: RequestContext) -> None:
        self._client = client
        self._ctx = ctx

    def find_visible(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None:
        query = f"?viewer={viewer_id}" if viewer_id is not None else ""
        try:
            payload = self._client.get(f"/internal/posts/{post_id}/visible{query}", ctx=self._ctx)
        except NotFoundError:
            return None
        if not bool(payload.get("visible", False)):
            return None
        raw_author = payload.get("authorId")
        if raw_author is None:
            return None
        author_id = int(raw_author)
        if author_id in excluded_user_ids:
            return None
        return VisiblePost(post_id=post_id, author_id=author_id)


def _session_factory(application: FastAPI) -> Callable[[], Session]:
    return lazy_session_factory(
        application,
        state_attr="social_session_factory",
        engine_attr="social_engine",
        schema=os.environ.get("SOCIAL_DB_SCHEMA") or None,
    )


def _resolve_content_client(application: FastAPI, signing_key: bytes) -> InternalClient | None:
    configured = getattr(application.state, "content_internal_client", None)
    if configured is not None:
        return cast(InternalClient, configured)
    base_url = os.environ.get("CONTENT_SERVICE_URL", "").strip()
    if not base_url:
        return None
    client = InternalClient(base_url, timeout_s=0.3, signing_key=signing_key)
    application.state.content_internal_client = client
    return client


def create_app(
    *,
    session_factory: Callable[[], Session] | None = None,
    internal_principal_key: bytes | None = None,
    content_client: InternalClient | None = None,
    block_cache: BlockCache | None = None,
    redis_client: redis.Redis | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Create the standalone Social microservice FastAPI application."""
    application = FastAPI(title="ToMateTo Social Service", version="0.1.0")
    install_service_http_handlers(application, graphql_path="/graphql")

    resolved_key = internal_principal_key or resolve_internal_principal_key() or TEST_KEY
    active_clock = clock or Clock()
    if block_cache is not None:
        active_cache: BlockCache = block_cache
    elif redis_client is not None:
        active_cache = RedisBlockCache(redis_client)
    elif os.environ.get("REDIS_URL", "").strip():
        active_cache = RedisBlockCache(
            redis.Redis.from_url(os.environ["REDIS_URL"].strip(), decode_responses=True)
        )
    else:
        active_cache = InMemoryBlockCache()

    application.state.internal_principal_key = resolved_key
    application.state.social_clock = active_clock
    application.state.graphql_clock = active_clock
    application.state.social_block_cache = active_cache

    if session_factory is not None:
        application.state.social_session_factory = session_factory
        application.state.graphql_session_factory = session_factory

    if content_client is not None:
        application.state.content_internal_client = content_client

    def _post_visibility_factory(ctx: RequestContext) -> InternalPostVisibility | None:
        client = _resolve_content_client(application, resolved_key)
        if client is None:
            return None
        return InternalPostVisibility(client, ctx=ctx)

    application.state.social_post_visibility_factory = _post_visibility_factory

    identity_url = os.environ.get("IDENTITY_SERVICE_URL", "").strip()
    if identity_url:
        profiles_client = InternalClient(identity_url, signing_key=resolved_key)

        def _profiles(ctx: RequestContext) -> IdentityProfiles:
            return IdentityProfiles(profiles_client, ctx)

        application.state.social_user_profile_lookup_factory = _profiles

    @application.get("/health")
    def health() -> dict[str, str]:
        """Health probe without touching the database."""
        return {"status": "ok", "service": "social"}

    def _graphql_context(request: Request) -> Iterator[RequestContext]:
        session = _session_factory(application)()
        try:
            scope = _SocialScope(
                session=session,
                session_verifier=NullSessionVerifier(),
                block_cache=active_cache,
            )
            yield build_principal_context(request, scope, clock=active_clock, key=resolved_key)
        finally:
            session.close()

    application.include_router(social_internal_router)
    application.include_router(
        GraphQLRouter(social_federation_schema, context_getter=_graphql_context),
        prefix="/graphql",
    )
    return application


app = create_app()

__all__ = ["InternalPostVisibility", "app", "create_app"]
