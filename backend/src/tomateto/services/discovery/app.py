"""Standalone FastAPI application for the Discovery microservice."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import cast

import redis
import strawberry
from fastapi import FastAPI, Request
from sqlalchemy import text
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.common_types import Post as CommonPost
from tomateto.service_kit.common_types import PostImage, PublicUser
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.http_principal import (
    NullSessionVerifier,
    build_principal_context,
    install_service_http_handlers,
    lazy_session_factory,
    resolve_internal_principal_key,
)
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import TEST_KEY
from tomateto.services.discovery.business.assistant_service import AssistantService
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.business.nearby_service import NearbyService
from tomateto.services.discovery.business.random_dish import RandomDishConfig, RandomDishService
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.search_view import SearchViewService
from tomateto.services.discovery.business.taste_analyzer import TasteAnalyzerService
from tomateto.services.discovery.business.taste_browse import (
    HttpVisibilityBatchGateway,
    TasteBrowseService,
    UnconfiguredVisibilityGateway,
    VisibilityBatchGateway,
)
from tomateto.services.discovery.business.taste_detail import (
    HttpTasteSourcesGateway,
    StaticTasteSourcesGateway,
    TasteDetailService,
    TasteSourcesGateway,
)
from tomateto.services.discovery.business.taste_profile_events import (
    TasteEventsService,
    TasteProfileService,
)
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.contracts import BlockLookup, SearchPostCards
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.dataaccess.taste_repository import (
    SqlTasteRepository,
    TasteStore,
)
from tomateto.services.discovery.dataaccess.trending_repository import TrendingSnapshotRepository
from tomateto.services.discovery.federation import schema as discovery_federation_schema
from tomateto.services.discovery.integration.ai_adapter import AiAdapter, AiProvider
from tomateto.services.discovery.internal_api import router as discovery_internal_router
from tomateto.services.discovery.presentation.graphql.random_dish import RandomDishDependencies
from tomateto.services.discovery.presentation.graphql.search import SearchDependencies
from tomateto.services.discovery.presentation.graphql.taste import TasteBrowseDependencies
from tomateto.services.discovery.presentation.graphql.trending import TrendingDependencies


@dataclass
class _DiscoveryScope:
    session: Session
    session_verifier: SessionVerifier
    excluded_ids: frozenset[int] | None = None


class InternalBlockLookup:
    """`BlockLookup` reading optional Redis `blocks:{userId}` then Social internal API."""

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
        client = self._redis
        if client is None:
            return None
        try:
            raw = client.get(f"blocks:{viewer_id}")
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


class ReadModelSearchPostCards:
    """Build lightweight `Post` stubs solely from Discovery's `search_documents` read model."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def build_search_cards(
        self,
        post_ids: list[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, CommonPost]:
        _ = viewer_id
        if not post_ids:
            return {}
        rows = self._session.execute(
            text(
                """
                SELECT post_id, author_id, dish_name, caption, first_image_url,
                       created_at, updated_at
                FROM search_documents
                WHERE post_id = ANY(CAST(:ids AS bigint[]))
                  AND NOT is_hidden
                  AND author_id <> ALL(CAST(:excluded AS bigint[]))
                """
            ),
            {"ids": post_ids, "excluded": list(excluded_user_ids)},
        ).mappings()
        cards: dict[int, CommonPost] = {}
        for row in rows:
            pid = int(row["post_id"])
            image_url = row["first_image_url"]
            images = (
                [PostImage(id=strawberry.ID("0"), url=str(image_url), position=0)]
                if image_url
                else []
            )
            cards[pid] = CommonPost(
                id=strawberry.ID(str(pid)),
                dish_name=str(row["dish_name"]),
                caption=row["caption"],
                images=images,
                author=PublicUser(
                    id=strawberry.ID(str(row["author_id"])),
                    display_name=None,
                    avatar_url=None,
                ),
                price_range=None,
                address=None,
                restaurant=None,
                recipe=None,
                feeling=None,
                latitude=None,
                longitude=None,
                like_count=0,
                is_liked_by_viewer=None,
                is_saved_by_viewer=None,
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
        return cards


def _session_factory(application: FastAPI) -> Callable[[], Session]:
    return lazy_session_factory(
        application,
        state_attr="discovery_session_factory",
        engine_attr="discovery_engine",
        schema=os.environ.get("DISCOVERY_DB_SCHEMA") or None,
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


def _session(ctx: RequestContext) -> Session:
    return cast(_DiscoveryScope, ctx.scope).session


def _excluded(ctx: RequestContext, application: FastAPI, signing_key: bytes) -> frozenset[int]:
    scope = cast(_DiscoveryScope, ctx.scope)
    if scope.excluded_ids is not None:
        return scope.excluded_ids
    viewer = ctx.principal
    if viewer is None:
        scope.excluded_ids = frozenset()
        return scope.excluded_ids
    direct_lookup = getattr(application.state, "discovery_block_lookup", None)
    if direct_lookup is not None:
        scope.excluded_ids = cast(BlockLookup, direct_lookup).for_viewer(viewer.user_id)
        return scope.excluded_ids
    client = _resolve_social_client(application, signing_key)
    if client is None:
        scope.excluded_ids = frozenset()
        return scope.excluded_ids
    lookup = InternalBlockLookup(
        client,
        ctx=ctx,
        redis_client=getattr(application.state, "redis_client", None),
    )
    scope.excluded_ids = lookup.for_viewer(viewer.user_id)
    return scope.excluded_ids


def create_app(
    *,
    session_factory: Callable[[], Session] | None = None,
    internal_principal_key: bytes | None = None,
    social_client: InternalClient | None = None,
    ai_provider: AiProvider | None = None,
    config: AssistantConfig | None = None,
    clock: Clock | None = None,
    redis_client: redis.Redis | None = None,
) -> FastAPI:
    """Create the standalone Discovery microservice FastAPI application."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _lifespan(app_inst: FastAPI):
        yield
        svc = getattr(app_inst.state, "taste_analyzer_service", None)
        if isinstance(svc, TasteAnalyzerService):
            svc.close()

    application = FastAPI(title="ToMateTo Discovery Service", version="0.1.0", lifespan=_lifespan)
    install_service_http_handlers(application, graphql_path="/graphql")

    resolved_key = internal_principal_key or resolve_internal_principal_key() or TEST_KEY
    active_clock = clock or Clock()
    active_config = config or AssistantConfig.from_env()
    adapter: AiProvider = ai_provider or AiAdapter(
        active_config.provider_url,
        active_config.provider_key,
        active_config.timeout_seconds,
        chat_model=active_config.chat_model,
        circuit_breaker_enabled=active_config.circuit_breaker_enabled,
        failure_threshold=active_config.circuit_failure_threshold,
        recovery_seconds=active_config.circuit_recovery_seconds,
    )

    application.state.internal_principal_key = resolved_key
    application.state.graphql_clock = active_clock
    application.state.discovery_clock = active_clock
    application.state.assistant_config = active_config

    if session_factory is not None:
        application.state.discovery_session_factory = session_factory
        application.state.graphql_session_factory = session_factory

    if redis_client is not None:
        application.state.redis_client = redis_client
    elif os.environ.get("REDIS_URL", "").strip():
        application.state.redis_client = redis.Redis.from_url(
            os.environ["REDIS_URL"].strip(), decode_responses=True
        )

    if social_client is not None:
        application.state.social_internal_client = social_client

    application.state.search_post_cards_factory = lambda ctx: ReadModelSearchPostCards(
        _session(ctx)
    )

    random_config = RandomDishConfig.from_env()

    def _random_dish(ctx: RequestContext) -> RandomDishDependencies:
        session = _session(ctx)
        return RandomDishDependencies(
            RandomDishService(
                session, config=random_config, catalog=TrendingSnapshotRepository(session)
            ),
            _excluded(ctx, application, resolved_key),
        )

    application.state.random_dish_service_factory = _random_dish
    application.state.nearby_service_factory = lambda ctx: NearbyService(
        SearchRepository(_session(ctx)),
        default_location=(active_config.default_latitude, active_config.default_longitude),
    )

    def _assistant(ctx: RequestContext, excluded: frozenset[int]) -> AssistantService:
        session = _session(ctx)
        return AssistantService(
            session,
            active_clock,
            adapter,
            WriteAuthorizationPolicy(),
            nearby_reader=SearchRepository(session),
            excluded_user_ids=excluded,
            default_location=(active_config.default_latitude, active_config.default_longitude),
        )

    def _trending_factory(ctx: RequestContext) -> TrendingDependencies:
        session = _session(ctx)
        return TrendingDependencies(
            TrendingService(session, tags_enabled=active_config.tags_enabled),
            _excluded(ctx, application, resolved_key),
        )

    def _search_factory(ctx: RequestContext) -> SearchDependencies:
        session = _session(ctx)
        cards_factory = getattr(application.state, "search_post_cards_factory", None)
        cards = (
            cast(Callable[[RequestContext], SearchPostCards], cards_factory)(ctx)
            if callable(cards_factory)
            else None
        )
        return SearchDependencies(
            SearchViewService(
                DiscoverySearchService(SearchRepository(session)),
                SearchDetailsRepository(session),
                cards,
            ),
            _excluded(ctx, application, resolved_key),
        )

    application.state.assistant_service_factory = lambda ctx: _assistant(
        ctx, _excluded(ctx, application, resolved_key)
    )
    application.state.assistant_owner_service_factory = lambda ctx: _assistant(ctx, frozenset())
    application.state.trending_service_factory = _trending_factory
    application.state.search_service_factory = _search_factory
    taste_analyzer = TasteAnalyzerService.from_env()
    application.state.taste_analyzer_service = taste_analyzer

    def _taste_store(ctx: RequestContext) -> TasteStore:
        override = getattr(application.state, "taste_store_override", None)
        if override is not None:
            return cast(TasteStore, override)
        return SqlTasteRepository(_session(ctx))

    def _taste_visibility() -> VisibilityBatchGateway:
        override = getattr(application.state, "taste_visibility_gateway", None)
        if override is not None:
            return cast(VisibilityBatchGateway, override)
        content_client = _resolve_content_client(application, resolved_key)
        if content_client is not None:
            return HttpVisibilityBatchGateway(content_client)
        return UnconfiguredVisibilityGateway()

    def _taste_sources() -> TasteSourcesGateway:
        override = getattr(application.state, "taste_sources_gateway", None)
        if override is not None:
            return cast(TasteSourcesGateway, override)
        content_client = _resolve_content_client(application, resolved_key)
        if content_client is not None:
            return HttpTasteSourcesGateway(content_client)
        return StaticTasteSourcesGateway({})

    def _taste_browse_factory(ctx: RequestContext) -> TasteBrowseDependencies:
        svc = TasteBrowseService(
            _taste_store(ctx),
            _taste_visibility(),
            active_clock,
            signing_key=resolved_key,
            default_location=(active_config.default_latitude, active_config.default_longitude),
        )
        return TasteBrowseDependencies(svc, _excluded(ctx, application, resolved_key))

    application.state.taste_profile_service_factory = lambda ctx: TasteProfileService(
        _taste_store(ctx), active_clock
    )
    application.state.taste_events_service_factory = lambda ctx: TasteEventsService(
        _taste_store(ctx), active_clock, visibility=_taste_visibility()
    )
    application.state.taste_browse_service_factory = _taste_browse_factory
    application.state.taste_detail_service_factory = lambda ctx: TasteDetailService(
        _taste_store(ctx),
        _taste_sources(),
        active_clock,
        ai_provider=adapter if active_config.provider_url and active_config.provider_key else None,
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        """Health probe without touching the database."""
        return {"status": "ok", "service": "discovery"}

    def _graphql_context(request: Request) -> Iterator[RequestContext]:
        session = _session_factory(application)()
        try:
            scope = _DiscoveryScope(
                session=session,
                session_verifier=NullSessionVerifier(),
            )
            yield build_principal_context(request, scope, clock=active_clock, key=resolved_key)
        finally:
            session.close()

    application.include_router(discovery_internal_router)
    application.include_router(
        GraphQLRouter(discovery_federation_schema, context_getter=_graphql_context),
        prefix="/graphql",
    )
    return application


app = create_app()

__all__ = ["InternalBlockLookup", "ReadModelSearchPostCards", "app", "create_app"]
