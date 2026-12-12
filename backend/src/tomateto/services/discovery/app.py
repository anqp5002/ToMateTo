"""Standalone Discovery subgraph for the Sprint A integration tests."""

import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import strawberry.federation
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter
from strawberry.tools import merge_types

from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, session_factory
from tomateto.service_kit.domain_errors import DomainError, IntegrationError
from tomateto.service_kit.graphql import RootSchema
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.principal import principal_from_claims, sign, unauthenticated, verify
from tomateto.services.discovery.business.assistant.assistant_service import AssistantService
from tomateto.services.discovery.business.assistant.config import AssistantConfig
from tomateto.services.discovery.business.discovery.trending_service import TrendingService
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.graphql.assistant.schema import AssistantMutation, AssistantQuery
from tomateto.services.discovery.graphql.discovery.trending import (
    TrendingDependencies,
    TrendingQuery,
)
from tomateto.services.discovery.graphql.federated_search import (
    FederatedSearchQuery,
    PublicUserReference,
)
from tomateto.services.discovery.integration.ai_adapter import AiAdapter


class InternalSessionVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise unauthenticated()


@dataclass
class DiscoveryScope:
    session: Session
    block_client: InternalClient | None
    session_verifier: InternalSessionVerifier
    exclusions: frozenset[int] | None = None

    def visible_ids(self, context: RequestContext) -> frozenset[int]:
        if self.exclusions is not None:
            return self.exclusions
        principal = context.principal
        if principal is None:
            self.exclusions = frozenset()
            return self.exclusions
        error = "Bộ lọc quyền xem tạm thời chưa sẵn sàng."
        if self.block_client is None:
            raise IntegrationError(error)
        response = self.block_client.get(f"/internal/blocks/{principal.user_id}", ctx=context)
        ids = response.get("excludedUserIds")
        if not isinstance(ids, list) or any(
            not isinstance(item, str) or not item.isascii() or not item.isdigit() or len(item) > 19
            for item in ids
        ):
            raise IntegrationError(error)
        values = frozenset(map(int, ids))
        if any(not 0 < item < 2**63 for item in values):
            raise IntegrationError(error)
        self.exclusions = values
        return values


class DiscoverySchema(RootSchema, strawberry.federation.Schema):
    """Federation SDL with the same execution contract as the Sprint A core."""


schema = DiscoverySchema(
    query=merge_types("Query", (FederatedSearchQuery, TrendingQuery, AssistantQuery)),
    mutation=merge_types("Mutation", (AssistantMutation,)),
    types=[PublicUserReference],
    enable_federation_2=True,
)


def _authenticate(
    request: Request, context: RequestContext, key: bytes, identity: InternalClient | None
) -> None:
    signed = request.headers.get("x-principal")
    if signed is not None:
        context.principal = verify(signed, key)
        context.principal_header = signed
        return
    authorization = request.headers.get("authorization")
    if authorization is None:
        return
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or identity is None:
        raise unauthenticated()
    response = identity.post("/internal/auth/verify", {"token": parts[1]}, ctx=context)
    try:
        context.principal = principal_from_claims(response)
    except ValueError:
        raise IntegrationError("Dịch vụ xác thực tạm thời chưa sẵn sàng.") from None
    context.principal_header = sign(context.principal, key)


def create_app(
    *,
    make_session: Callable[[], Session] | None = None,
    principal_key: bytes | None = None,
    block_client: InternalClient | None = None,
    identity_client: InternalClient | None = None,
) -> FastAPI:
    clock = Clock()
    config = AssistantConfig.from_env()
    adapter = AiAdapter(
        config.provider_url,
        config.provider_key,
        config.timeout_seconds,
        circuit_breaker_enabled=config.circuit_breaker_enabled,
        failure_threshold=config.circuit_failure_threshold,
        recovery_seconds=config.circuit_recovery_seconds,
    )
    social_url = os.getenv("DISCOVERY_SOCIAL_URL")
    blocks = block_client or (InternalClient(social_url) if social_url else None)
    identity_url = os.getenv("DISCOVERY_IDENTITY_URL")
    identity = identity_client or (InternalClient(identity_url) if identity_url else None)
    signing_key = (
        principal_key
        if principal_key is not None
        else os.getenv("INTERNAL_PRINCIPAL_KEY", "").encode()
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = None
        if make_session is None:
            engine = make_engine(os.getenv("DATABASE_URL"))
            application.state.discovery_session = session_factory(engine)
        else:
            application.state.discovery_session = make_session
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    application = FastAPI(title="ToMateTo Discovery", lifespan=lifespan)

    def request_context(request: Request) -> Iterator[RequestContext]:
        if not signing_key:
            raise HTTPException(status_code=503, detail={"code": "INTEGRATION_UNAVAILABLE"})
        with application.state.discovery_session() as session:
            scope = DiscoveryScope(session, blocks, InternalSessionVerifier())
            context = RequestContext(None, scope, clock)
            context.request = request
            try:
                _authenticate(request, context, signing_key, identity)
            except DomainError as error:
                context.auth_error = error
            yield context

    def assistant_factory(context: RequestContext) -> AssistantService:
        scope = _scope(context)
        return AssistantService(
            scope.session,
            clock,
            adapter,
            WriteAuthorizationPolicy(),
            nearby_reader=SearchRepository(scope.session),
            excluded_user_ids=scope.visible_ids(context),
            default_location=(config.default_latitude, config.default_longitude),
        )

    def trending_factory(context: RequestContext) -> TrendingDependencies:
        scope = _scope(context)
        return TrendingDependencies(
            TrendingService(scope.session, tags_enabled=config.tags_enabled),
            scope.visible_ids(context),
        )

    application.state.assistant_service_factory = assistant_factory
    application.state.trending_service_factory = trending_factory
    application.include_router(
        GraphQLRouter(schema, context_getter=request_context), prefix="/graphql"
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


def _scope(context: RequestContext) -> DiscoveryScope:
    scope = context.scope
    if not isinstance(scope, DiscoveryScope):
        raise RuntimeError("Expected a Discovery request scope.")
    return scope


app = create_app()
