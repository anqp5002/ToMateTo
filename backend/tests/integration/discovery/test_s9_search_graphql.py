"""Search GraphQL with real PostgreSQL repositories and request-scoped exclusions."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import strawberry
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.requests import Request
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.bootstrap.identity_scope import build_identity_service
from tomateto.business.identity.config import IdentityConfig
from tomateto.contract.search import Post, User
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext, SessionVerifier
from tomateto.presentation.graphql.schema import schema
from tomateto.service_kit.clock import FixedClock
from tomateto.services.discovery.business.discovery.search_service import DiscoverySearchService
from tomateto.services.discovery.business.discovery.search_view import SearchViewService
from tomateto.services.discovery.dataaccess.discovery.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.graphql.discovery.search import SearchDependencies


@dataclass
class Scope:
    session_verifier: SessionVerifier


def test_search_graphql_validates_paginates_and_rejects_unwired_post_cards(
    db_session: Session, identity_config: IdentityConfig, clock: FixedClock
) -> None:
    viewer = insert_user(db_session.connection())
    blocked = insert_user(db_session.connection())
    for name in ("Phở search test 1", "Phở search test 2"):
        dish = insert_dish(db_session.connection(), name=name)
        db_session.execute(
            text("UPDATE dishes SET name_normalized = :name WHERE id = :id"),
            {"name": name.replace("Phở", "pho").lower(), "id": dish},
        )
    blocked_dish = insert_dish(db_session.connection(), name="Phở blocked test")
    db_session.execute(
        text("UPDATE dishes SET name_normalized = 'pho blocked test' WHERE id = :id"),
        {"id": blocked_dish},
    )
    insert_post(db_session.connection(), user_id=blocked, dish_id=blocked_dish)
    db_session.execute(
        text("INSERT INTO user_blocks(blocker_id, blocked_id) VALUES (:v, :b)"),
        {"v": viewer, "b": blocked},
    )
    service = SearchViewService(
        DiscoverySearchService(SearchRepository(db_session)),
        SearchDetailsRepository(db_session),
        None,
    )
    app = FastAPI()
    app.state.search_service_factory = lambda context: SearchDependencies(
        service, frozenset(BlockRepository(db_session).list_blocked_user_ids(viewer))
    )
    scope = Scope(build_identity_service(db_session, identity_config, clock))
    context = RequestContext(Principal(viewer, uuid4(), 0), scope, clock)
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
    visible_post = insert_post(db_session.connection(), user_id=viewer, dish_id=blocked_dish)
    missing_builder = schema.execute_sync(blocked_query, context_value=context)
    assert missing_builder.errors and missing_builder.errors[0].extensions is not None
    assert missing_builder.errors[0].extensions["code"] == "INTEGRATION_UNAVAILABLE"

    class CardsFromLeadInterface:
        def build_search_cards(
            self, post_ids: list[int], viewer_id: int | None, *, excluded_user_ids: frozenset[int]
        ) -> dict[int, Post]:
            assert post_ids == [visible_post]
            assert viewer_id == viewer and blocked in excluded_user_ids
            now = datetime.now(tz=UTC)
            return {
                visible_post: Post(
                    id=strawberry.ID(str(visible_post)),
                    dish_name="Phở blocked test",
                    caption=None,
                    images=[],
                    author=User(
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
                    created_at=now,
                    updated_at=now,
                )
            }

    projected = SearchViewService(
        DiscoverySearchService(SearchRepository(db_session)),
        SearchDetailsRepository(db_session),
        CardsFromLeadInterface(),
    )
    app.state.search_service_factory = lambda context: SearchDependencies(
        projected, frozenset(BlockRepository(db_session).list_blocked_user_ids(viewer))
    )
    cards = schema.execute_sync(
        '{ search(query: "pho blocked test", type: POST) '
        "{ edges { node { post { id likeCount isLikedByViewer } } } } }",
        context_value=context,
    )
    assert cards.errors is None and cards.data is not None
    card = cards.data["search"]["edges"][0]["node"]["post"]
    assert card == {"id": str(visible_post), "likeCount": 42, "isLikedByViewer": True}
