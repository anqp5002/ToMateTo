"""Standalone FastAPI application for the Notification microservice."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, cast

import strawberry
from fastapi import FastAPI, Request
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter
from strawberry.types import Info

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier, require_principal
from tomateto.service_kit.http_principal import (
    NullSessionVerifier,
    SubgraphSchema,
    build_principal_context,
    install_service_http_handlers,
    lazy_session_factory,
    resolve_internal_principal_key,
)
from tomateto.service_kit.principal import TEST_KEY
from tomateto.services.notification.dataaccess.notification_repository import NotificationRepository


@dataclass
class _NotificationScope:
    session: Session
    session_verifier: SessionVerifier


@strawberry.type
class NotificationConsumerStatus:
    """Status summary for the Notification event consumer."""

    service: str
    consumer: str
    subscribed_events: list[str]


@strawberry.type(name="Query")
class NotificationQuery:
    """Minimal GraphQL root for the standalone Notification service."""

    @strawberry.field
    def notification_consumer_status(self) -> NotificationConsumerStatus:
        return NotificationConsumerStatus(
            service="notification",
            consumer="notification",
            subscribed_events=["PostLiked"],
        )

    @strawberry.field
    def unread_notification_count(self, info: Info[RequestContext, None]) -> int:
        principal = require_principal(info.context)
        session = cast(Session, cast(Any, info.context.scope).session)
        return NotificationRepository(session).unread_count(principal.user_id)


schema = SubgraphSchema(query=NotificationQuery, enable_federation_2=True)


def export_sdl() -> str:
    """Export the same Federation schema served at /graphql."""
    return schema.as_str()


def _session_factory(application: FastAPI) -> Callable[[], Session]:
    return lazy_session_factory(
        application,
        state_attr="notification_session_factory",
        engine_attr="notification_engine",
        schema=os.environ.get("NOTIFICATION_DB_SCHEMA") or None,
    )


def create_app(
    *,
    session_factory: Callable[[], Session] | None = None,
    internal_principal_key: bytes | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Create the standalone Notification microservice FastAPI application."""
    application = FastAPI(title="ToMateTo Notification Service", version="0.1.0")
    install_service_http_handlers(application, graphql_path="/graphql")

    resolved_key = internal_principal_key or resolve_internal_principal_key() or TEST_KEY
    active_clock = clock or Clock()
    application.state.internal_principal_key = resolved_key
    application.state.notification_clock = active_clock
    application.state.graphql_clock = active_clock
    if session_factory is not None:
        application.state.notification_session_factory = session_factory
        application.state.graphql_session_factory = session_factory

    @application.get("/health")
    def health() -> dict[str, str]:
        """Health probe without touching the database."""
        return {"status": "ok", "service": "notification"}

    @application.get("/consumers/status")
    def consumers_status() -> dict[str, Any]:
        """Expose configured consumer metadata for health and readiness checks."""
        return {
            "service": "notification",
            "consumer": "notification",
            "subscribedEvents": ["PostLiked"],
        }

    def _graphql_context(request: Request) -> Iterator[RequestContext]:
        session = _session_factory(application)()
        try:
            scope = _NotificationScope(session=session, session_verifier=NullSessionVerifier())
            yield build_principal_context(request, scope, clock=active_clock, key=resolved_key)
        finally:
            session.close()

    application.include_router(
        GraphQLRouter(schema, context_getter=_graphql_context),
        prefix="/graphql",
    )
    return application


app = create_app()

__all__ = ["NotificationConsumerStatus", "NotificationQuery", "app", "create_app", "export_sdl"]
