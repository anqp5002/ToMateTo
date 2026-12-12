"""GraphQL trending uses real Discovery services and read models."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy.orm import Session
from starlette.requests import Request
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.principal import Principal
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.presentation.graphql.trending import (
    TrendingDependencies,
    TrendingQuery,
)


class _DummyVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("not used")


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_trending_graphql_waiting_and_excludes_blocked_before_page(
    session: Session, clock: FixedClock
) -> None:
    conn = session.connection()
    viewer = insert_user(conn)
    blocked = insert_user(conn)
    visible_dish = insert_dish(conn, name="Món hiển thị")
    blocked_dish = insert_dish(conn, name="Món bị chặn")
    visible_post = insert_post(conn, user_id=viewer, dish_id=visible_dish)
    blocked_post = insert_post(conn, user_id=blocked, dish_id=blocked_dish)
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(visible_dish, "Món hiển thị", updated_at=now)
    rm.upsert_dish(blocked_dish, "Món bị chặn", updated_at=now)
    rm.upsert_search_document(
        post_id=visible_post,
        author_id=viewer,
        dish_id=visible_dish,
        dish_name="Món hiển thị",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )
    rm.upsert_search_document(
        post_id=blocked_post,
        author_id=blocked,
        dish_id=blocked_dish,
        dish_name="Món bị chặn",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )

    app = FastAPI()
    service = TrendingService(session)
    app.state.trending_service_factory = lambda context: TrendingDependencies(
        service, frozenset({blocked})
    )
    context = RequestContext(Principal(viewer, uuid4(), 0), Scope(_DummyVerifier()), clock)
    context.request = Request({"type": "http", "headers": [], "app": app})
    schema = strawberry.Schema(query=TrendingQuery)
    query = (
        "{ trending(page: {first: 1}) { state edges { node { id name } } "
        "pageInfo { hasNextPage } } }"
    )
    before = schema.execute_sync(query, context_value=context)
    assert before.errors is None and before.data is not None
    assert before.data["trending"]["state"] == "WAITING"
    service.refresh_trending_snapshot(now + timedelta(seconds=1))
    after = schema.execute_sync(query, context_value=context)
    assert after.errors is None and after.data is not None
    nodes = after.data["trending"]["edges"]
    assert [node["node"]["id"] for node in nodes] == [str(visible_dish)]
