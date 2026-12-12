"""Request-owned GraphQL dependencies for the S9 discovery operations."""

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from threading import Lock
from typing import Any, Protocol, cast

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from tomateto.bootstrap.identity_scope import build_identity_service
from tomateto.bootstrap.search_post_cards import build_search_post_cards
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.presentation.graphql.context import ContextFactory, RequestContext, SessionVerifier
from tomateto.presentation.graphql.social.block_filter_context import block_filter_for
from tomateto.service_kit import exceptions as shared_errors
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.domain_errors import AuthorizationError, IntegrationError
from tomateto.service_kit.identity import Principal as ContentPrincipal
from tomateto.services.discovery.business.assistant.assistant_service import AssistantService
from tomateto.services.discovery.business.assistant.config import AssistantConfig
from tomateto.services.discovery.business.discovery.search_service import DiscoverySearchService
from tomateto.services.discovery.business.discovery.search_view import (
    SearchPostCards,
    SearchViewService,
)
from tomateto.services.discovery.business.discovery.trending_service import TrendingService
from tomateto.services.discovery.dataaccess.discovery.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.graphql.discovery.search import SearchDependencies
from tomateto.services.discovery.graphql.discovery.trending import TrendingDependencies
from tomateto.services.discovery.integration.ai_adapter import AiAdapter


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


def session_factory_for(application: object) -> Callable[[], Session]:
    """Return the app-wide session factory, creating the single engine lazily."""
    state = cast(Any, application).state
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
    return cast(Callable[[], Session], factory)


def content_principal(request: Request, session: Session) -> ContentPrincipal | None:
    """Verify the bearer token for REST media routes using the shared error tree."""
    state = request.app.state
    try:
        verifier = build_identity_service(
            session, state.identity_config, cast(Clock, state.graphql_clock)
        )
        principal = (
            ContextFactory(cast(Clock, state.graphql_clock))
            .build(request, GraphQLScope(session, verifier))
            .principal
        )
    except AuthorizationError as error:
        raise shared_errors.AuthorizationError(error.code) from None
    finally:
        # End the verifier read transaction before service-owned writes.
        session.rollback()
    if principal is None:
        return None
    return ContentPrincipal(principal.user_id, str(principal.jti), principal.version)


def request_context(request: Request) -> Iterator[RequestContext]:
    state = request.app.state
    session = session_factory_for(request.app)()
    try:
        clock = cast(Clock, state.graphql_clock)
        verifier = build_identity_service(session, state.identity_config, clock)
        scope = GraphQLScope(session, verifier)
        try:
            context = ContextFactory(clock).build_lenient(request, scope)
        finally:
            # End the verifier read transaction before service-owned writes.
            session.rollback()
        yield context
    finally:
        session.close()


def configure_graphql(request_app: object) -> None:
    """Install request-local factories on a FastAPI application."""
    from fastapi import FastAPI

    application = cast(FastAPI, request_app)
    state = application.state
    config = AssistantConfig.from_env()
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
    state.assistant_service_factory = lambda ctx: AssistantService(
        _session(ctx),
        clock,
        adapter,
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(_session(ctx)),
        excluded_user_ids=_excluded(ctx),
        default_location=(config.default_latitude, config.default_longitude),
    )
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
    state.block_filter_for = block_filter_for
    state.search_post_cards_factory = build_search_post_cards
