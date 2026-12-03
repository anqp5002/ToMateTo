"""Request-owned GraphQL dependencies for Discovery and Assistant."""

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from threading import Lock
from typing import Protocol, cast

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from tomateto._stubs.clock import Clock
from tomateto._stubs.db import make_engine, session_factory
from tomateto._stubs.errors import AuthorizationError, IntegrationError
from tomateto.bootstrap.identity_scope import build_identity_service
from tomateto.business.assistant.assistant_service import AssistantService
from tomateto.business.assistant.config import AssistantConfig
from tomateto.business.discovery.nearby_service import NearbyService
from tomateto.business.discovery.random_dish import RandomDishConfig, RandomDishService
from tomateto.business.discovery.search_service import DiscoverySearchService
from tomateto.business.discovery.search_view import SearchPostCards, SearchViewService
from tomateto.business.discovery.trending_service import TrendingService
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.dataaccess.discovery.search_details import SearchDetailsRepository
from tomateto.dataaccess.discovery.search_repository import SearchRepository
from tomateto.integration.ai_adapter import AiAdapter
from tomateto.presentation.graphql.context import ContextFactory, RequestContext, SessionVerifier
from tomateto.presentation.graphql.discovery.random_dish import RandomDishDependencies
from tomateto.presentation.graphql.discovery.search import SearchDependencies
from tomateto.presentation.graphql.discovery.trending import TrendingDependencies


@dataclass
class GraphQLScope:
    session: Session
    session_verifier: SessionVerifier
    excluded_ids: frozenset[int] | None = None


class RequestBlockFilter(Protocol):
    def for_viewer(self, viewer_id: int) -> frozenset[int]: ...


BlockFilterFactory = Callable[[RequestContext], RequestBlockFilter]


def _session(context: RequestContext) -> Session:
    return cast(GraphQLScope, context.scope).session


def _excluded(context: RequestContext) -> frozenset[int]:
    scope = cast(GraphQLScope, context.scope)
    if scope.excluded_ids is None:
        viewer = context.principal
        if viewer is None:
            scope.excluded_ids = frozenset()
        else:
            request = context.request
            factory = getattr(request.app.state, "block_filter_for", None) if request else None
            if factory is None:
                raise IntegrationError("Bộ lọc quyền xem tạm thời chưa sẵn sàng.")
            block_filter = cast(BlockFilterFactory, factory)(context)
            scope.excluded_ids = block_filter.for_viewer(viewer.user_id)
    return scope.excluded_ids


def request_context(request: Request) -> Iterator[RequestContext]:
    state = request.app.state
    factory = getattr(state, "graphql_session_factory", None)
    if factory is None:
        with state.graphql_factory_lock:
            factory = getattr(state, "graphql_session_factory", None)
            if factory is None:
                url = os.environ.get("DATABASE_URL")
                if not url:
                    raise HTTPException(status_code=503, detail="Cơ sở dữ liệu chưa được cấu hình.")
                engine = make_engine(url)
                state.graphql_engine = engine
                factory = session_factory(engine)
                state.graphql_session_factory = factory
    session = cast(Callable[[], Session], factory)()
    try:
        clock = cast(Clock, state.graphql_clock)
        verifier = build_identity_service(session, state.identity_config, clock)
        scope = GraphQLScope(session, verifier)
        try:
            context = ContextFactory(clock).build(request, scope)
        except AuthorizationError as error:
            raise HTTPException(status_code=401, detail=error.message) from None
        yield context
    finally:
        session.close()


def configure_graphql(request_app: object) -> None:
    """Install request-local factories on a FastAPI application."""
    from fastapi import FastAPI

    application = cast(FastAPI, request_app)
    state = application.state
    config = AssistantConfig.from_env()
    random_dish_config = RandomDishConfig.from_env()
    clock = Clock()
    adapter = AiAdapter(
        config.provider_url,
        config.provider_key,
        config.timeout_seconds,
        circuit_breaker_enabled=config.circuit_breaker_enabled,
        failure_threshold=config.circuit_failure_threshold,
        recovery_seconds=config.circuit_recovery_seconds,
    )
    state.graphql_clock = clock
    state.graphql_factory_lock = Lock()
    state.assistant_config = config
    state.nearby_service_factory = lambda ctx: NearbyService(
        SearchRepository(_session(ctx)),
        default_location=(config.default_latitude, config.default_longitude),
    )
    state.random_dish_service_factory = lambda ctx: RandomDishDependencies(
        RandomDishService(_session(ctx), config=random_dish_config), _excluded(ctx)
    )

    def assistant_service(context: RequestContext, excluded: frozenset[int]) -> AssistantService:
        session = _session(context)
        return AssistantService(
            session,
            clock,
            adapter,
            WriteAuthorizationPolicy(),
            nearby_reader=SearchRepository(session),
            excluded_user_ids=excluded,
            default_location=(config.default_latitude, config.default_longitude),
        )

    state.assistant_service_factory = lambda ctx: assistant_service(ctx, _excluded(ctx))
    state.assistant_owner_service_factory = lambda ctx: assistant_service(ctx, frozenset())
    state.trending_service_factory = lambda ctx: TrendingDependencies(
        TrendingService(_session(ctx), tags_enabled=config.tags_enabled), _excluded(ctx)
    )

    def search_factory(context: RequestContext) -> SearchDependencies:
        session = _session(context)
        cards_factory = getattr(state, "search_post_cards_factory", None)
        cards = (
            cast(Callable[[RequestContext], SearchPostCards], cards_factory)(context)
            if cards_factory
            else None
        )
        return SearchDependencies(
            SearchViewService(
                DiscoverySearchService(SearchRepository(session)),
                SearchDetailsRepository(session),
                cards,
            ),
            _excluded(context),
        )

    state.search_service_factory = search_factory
