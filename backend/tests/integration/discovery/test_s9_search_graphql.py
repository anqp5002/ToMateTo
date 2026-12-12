"""Search GraphQL with real PostgreSQL read models and request-scoped exclusions."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy.orm import Session
from starlette.requests import Request

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.common_types import Post, PublicUser
from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
from tomateto.service_kit.principal import Principal
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.search_view import SearchViewService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.presentation.graphql.schema import schema
from tomateto.services.discovery.presentation.graphql.search import SearchDependencies


class _DummyVerifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("not used")


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_search_graphql_validates_paginates_and_rejects_unwired_post_cards(
    session: Session, clock: FixedClock
) -> None:
    viewer = 1
    blocked = 2
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(101, "Phở search test 1", updated_at=now)
    rm.upsert_dish(102, "Phở search test 2", updated_at=now)
    rm.upsert_dish(103, "Phở blocked test", updated_at=now)
    rm.upsert_search_document(
        post_id=201,
        author_id=blocked,
        dish_id=103,
        dish_name="Phở blocked test",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )

    service = SearchViewService(
        DiscoverySearchService(SearchRepository(session)),
        SearchDetailsRepository(session),
        None,
    )
    app = FastAPI()
    app.state.search_service_factory = lambda context: SearchDependencies(
        service, frozenset({blocked})
    )
    context = RequestContext(Principal(viewer, uuid4(), 0), Scope(_DummyVerifier()), clock)
    context.request = Request({"type": "http", "headers": [], "app": app})
    query = """query($after: Cursor) { search(query: "pho search test", type: DISH,
        page: {first: 1, after: $after}) { edges { node { type dish { id name } } }
        pageInfo { endCursor hasNextPage } } }"""
    first = schema.execute_sync(query, context_value=context)
    assert first.errors is None and first.data is not None
    first_page = first.data["search"]
    assert len(first_page["edges"]) == 1 and first_page["pageInfo"]["hasNextPage"]
    second = schema.execute_sync(
        query, variable_values={"after": first_page["pageInfo"]["endCursor"]}, context_value=context
    )
    assert second.errors is None and second.data is not None
    assert (
        second.data["search"]["edges"][0]["node"]["dish"]["id"]
        != first_page["edges"][0]["node"]["dish"]["id"]
    )
    invalid = schema.execute_sync(
        '{ search(query: "x") { edges { cursor } } }', context_value=context
    )
    assert invalid.errors and invalid.errors[0].extensions is not None
    assert invalid.errors[0].extensions["code"] == "VALIDATION_FAILED"
    zero = schema.execute_sync(
        '{ search(query: "pho", page: {first: 0}) { edges { cursor } } }', context_value=context
    )
    assert zero.errors and zero.errors[0].extensions is not None
    assert zero.errors[0].extensions["code"] == "VALIDATION_FAILED"
    blocked_query = '{ search(query: "pho blocked test", type: POST) { edges { cursor } } }'
    blocked_result = schema.execute_sync(blocked_query, context_value=context)
    assert blocked_result.errors is None and blocked_result.data is not None
    assert blocked_result.data["search"]["edges"] == []

    visible_post = 202
    rm.upsert_search_document(
        post_id=visible_post,
        author_id=viewer,
        dish_id=103,
        dish_name="Phở blocked test",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )
    missing_builder = schema.execute_sync(blocked_query, context_value=context)
    assert missing_builder.errors and missing_builder.errors[0].extensions is not None
    assert missing_builder.errors[0].extensions["code"] == "INTEGRATION_UNAVAILABLE"

    class CardsFromLeadInterface:
        def build_search_cards(
            self, post_ids: list[int], viewer_id: int | None, *, excluded_user_ids: frozenset[int]
        ) -> dict[int, Post]:
            assert post_ids == [visible_post]
            assert viewer_id == viewer and blocked in excluded_user_ids
            now_inner = datetime.now(tz=UTC)
            return {
                visible_post: Post(
                    id=strawberry.ID(str(visible_post)),
                    dish_name="Phở blocked test",
                    caption=None,
                    images=[],
                    author=PublicUser(
                        id=strawberry.ID(str(viewer)), display_name="Tác giả", avatar_url=None
                    ),
                    price_range=None,
                    address=None,
                    restaurant=None,
                    recipe=None,
                    feeling=None,
                    latitude=None,
                    longitude=None,
                    like_count=42,
                    is_liked_by_viewer=True,
                    is_saved_by_viewer=False,
                    created_at=now_inner,
                    updated_at=now_inner,
                )
            }

    projected = SearchViewService(
        DiscoverySearchService(SearchRepository(session)),
        SearchDetailsRepository(session),
        CardsFromLeadInterface(),
    )
    app.state.search_service_factory = lambda context: SearchDependencies(
        projected, frozenset({blocked})
    )
    cards = schema.execute_sync(
        '{ search(query: "pho blocked test", type: POST) '
        "{ edges { node { post { id likeCount isLikedByViewer } } } } }",
        context_value=context,
    )
    assert cards.errors is None and cards.data is not None
    card = cards.data["search"]["edges"][0]["node"]["post"]
    assert card == {"id": str(visible_post), "likeCount": 42, "isLikedByViewer": True}
