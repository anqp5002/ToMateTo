"""GraphQL trending uses real S9 services and S8 PostgreSQL repositories."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.requests import Request
from tests.support.factories import insert_post, insert_user

from tomateto.bootstrap.identity_scope import build_identity_service
from tomateto.business.identity.config import IdentityConfig
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext, SessionVerifier
from tomateto.service_kit.clock import FixedClock
from tomateto.services.discovery.business.discovery.trending_service import TrendingService
from tomateto.services.discovery.graphql.discovery.trending import (
    TrendingDependencies,
    TrendingQuery,
)


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_trending_graphql_waiting_and_excludes_blocked_before_page(
    db_session: Session, identity_config: IdentityConfig, clock: FixedClock
) -> None:
    viewer = insert_user(db_session.connection())
    blocked = insert_user(db_session.connection())
    visible_post = insert_post(db_session.connection(), user_id=viewer)
    blocked_post = insert_post(db_session.connection(), user_id=blocked)
    db_session.execute(
        text("INSERT INTO user_blocks(blocker_id, blocked_id) VALUES (:viewer, :blocked)"),
        {"viewer": viewer, "blocked": blocked},
    )
    app = FastAPI()
    service = TrendingService(db_session)
    app.state.trending_service_factory = lambda context: TrendingDependencies(
        service, frozenset(BlockRepository(db_session).list_blocked_user_ids(viewer))
    )
    scope = Scope(build_identity_service(db_session, identity_config, clock))
    context = RequestContext(Principal(viewer, uuid4(), 0), scope, clock)
    context.request = Request({"type": "http", "headers": [], "app": app})
    schema = strawberry.Schema(query=TrendingQuery)
    query = (
        "{ trending(page: {first: 1}) { state edges { node { id name } } "
        "pageInfo { hasNextPage } } }"
    )
    before = schema.execute_sync(query, context_value=context)
    assert before.errors is None and before.data is not None
    assert before.data["trending"]["state"] == "WAITING"
    service.refresh_trending_snapshot(datetime.now(tz=UTC) + timedelta(seconds=1))
    after = schema.execute_sync(query, context_value=context)
    assert after.errors is None and after.data is not None
    nodes = after.data["trending"]["edges"]
    dish_ids = db_session.execute(
        text("SELECT id, dish_id FROM posts WHERE id IN (:visible, :blocked)"),
        {"visible": visible_post, "blocked": blocked_post},
    ).all()
    expected = next(row.dish_id for row in dish_ids if row.id == visible_post)
    assert [node["node"]["id"] for node in nodes] == [str(expected)]
