"""Request-owned GraphQL dependencies for Discovery operations."""

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from threading import Lock
from typing import Any, Protocol, cast

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from tomateto.bootstrap.adapters.content_adapters import (
    ServiceTrendingLookup,
    SqlAuthorLookup,
    SqlViewerStateLookup,
)
from tomateto.bootstrap.adapters.discovery_adapters import SqlSeedCatalog
from tomateto.bootstrap.adapters.social_adapters import (
    SqlPostCardsLookup,
    SqlPostVisibility,
    SqlUserProfileLookup,
)
from tomateto.bootstrap.search_post_cards import build_search_post_cards
from tomateto.service_kit import errors as shared_errors
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.errors import AuthorizationError, IntegrationError
from tomateto.service_kit.graphql_context import ContextFactory, RequestContext, SessionVerifier
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal as ContentPrincipal
from tomateto.services.discovery.business.assistant_service import AssistantService
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.business.nearby_service import NearbyService
from tomateto.services.discovery.business.random_dish import RandomDishConfig, RandomDishService
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.search_view import SearchViewService
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.contracts import SearchPostCards
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.integration.ai_adapter import AiAdapter
from tomateto.services.discovery.presentation.graphql.random_dish import RandomDishDependencies
from tomateto.services.discovery.presentation.graphql.search import SearchDependencies
from tomateto.services.discovery.presentation.graphql.trending import TrendingDependencies
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository
from tomateto.services.social.business.block_cache import InMemoryBlockCache
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for


def build_identity_service(
    session: Session, config: IdentityConfig, clock: Clock
) -> IdentityService:
    """Construct the Identity service with the caller's request-owned session."""
    return IdentityService(
        AccountRepository(session),
        SessionRepository(session),
        SessionTokenService(config, clock),
    )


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
        raise shared_errors.SharedAuthorizationError(error.code) from None
    finally:
        # End the verifier read transaction before service-owned writes.
        session.rollback()
    if principal is None:
        return None
    return ContentPrincipal(principal.user_id, principal.jti, principal.version)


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
        RandomDishService(
            _session(ctx), config=random_dish_config, catalog=SqlSeedCatalog(_session(ctx))
        ),
        _excluded(ctx),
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
    state.block_filter_for = block_filter_for
    state.search_post_cards_factory = build_search_post_cards

    # Cross-service adapters for Content
    if getattr(state, "social_block_cache", None) is None:
        state.social_block_cache = InMemoryBlockCache()
    state.author_lookup_for = lambda ctx: SqlAuthorLookup(_session(ctx))
    state.viewer_state_lookup_for = lambda ctx: SqlViewerStateLookup(_session(ctx))
    state.block_lookup_for = block_filter_for
    state.media_block_lookup_for = lambda session: BlockFilter(
        BlockRepository(session), cache=getattr(state, "social_block_cache", None)
    )
    state.trending_lookup_for = lambda ctx: ServiceTrendingLookup(
        TrendingService(_session(ctx), tags_enabled=config.tags_enabled)
    )

    # Cross-service adapters for Social
    state.social_post_visibility_factory = lambda ctx: SqlPostVisibility(_session(ctx))
    state.social_user_profile_lookup_factory = lambda ctx: SqlUserProfileLookup(_session(ctx))
    state.social_post_cards_lookup_factory = lambda ctx: SqlPostCardsLookup(_session(ctx))
