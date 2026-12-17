"""Sprint A runs the S10 queries with local projections and the shared GraphQL app."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from tests.support.factories import insert_post

from tomateto.bootstrap.adapters.discovery_adapters import SqlSeedCatalog
from tomateto.main import app
from tomateto.services.discovery.business.random_dish import RandomDishConfig, RandomDishService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.trending_repository import (
    SnapshotScore,
    TrendingSnapshotRepository,
)
from tomateto.services.discovery.domain.trending import TrendingRun
from tomateto.services.identity.business.config import IdentityConfig


def test_guest_nearby_and_random_dish(
    session: Session, identity_config: IdentityConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    monkeypatch.setenv("ASSISTANT_DEFAULT_LATITUDE", "21")
    monkeypatch.setenv("ASSISTANT_DEFAULT_LONGITUDE", "105")
    now = datetime.now(UTC)
    repo = ReadModelRepository(session)
    for ident, lat in ((1, 21.01), (2, 21.0), (3, 21.1)):
        repo.upsert_restaurant(ident, f"Quán {ident}", None, lat, 105.0, updated_at=now)
    factory = sessionmaker(bind=session.connection(), join_transaction_mode="create_savepoint")
    with TestClient(app) as client:
        app.state.graphql_session_factory = factory
        query = """query Nearby($location: LocationInput) {
            nearbyPlaces(location: $location) { usedDefaultLocation places {id distanceMeters} }
            randomDish {state dish { id } }
        }"""
        result = client.post("/graphql", json={"query": query}).json()
        assert "errors" not in result
        nearby = result["data"]["nearbyPlaces"]
        assert nearby["usedDefaultLocation"]
        assert [r["id"] for r in nearby["places"]] == ["2", "1"]
        assert nearby["places"][0]["distanceMeters"] == 0
        assert result["data"]["randomDish"] == {"state": "EMPTY", "dish": None}
        session.execute(text("UPDATE dishes SET is_seed=true WHERE id=1"))
        position = {"latitude": 21.1, "longitude": 105}
        result = client.post(
            "/graphql", json={"query": query, "variables": {"location": position}}
        ).json()
        assert result["data"]["nearbyPlaces"] == {
            "usedDefaultLocation": False,
            "places": [{"id": "3", "distanceMeters": 0}],
        }
        assert result["data"]["randomDish"] == {"state": "READY", "dish": {"id": "1"}}
        position["latitude"] = 91
        error = client.post(
            "/graphql", json={"query": query, "variables": {"location": position}}
        ).json()
        assert error["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "LOCATION_INVALID"


def test_random_dish_blocked_post_can_only_yield_an_independent_seed(session: Session) -> None:
    now = datetime.now(UTC)
    post_id = insert_post(session.connection(), user_id=2, dish_id=1)
    rm = ReadModelRepository(session)
    rm.upsert_dish(1, "Phở bò", updated_at=now)
    rm.upsert_search_document(
        post_id=post_id,
        author_id=2,
        dish_id=1,
        dish_name="Phở bò",
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )
    run = TrendingSnapshotRepository(session).publish(
        TrendingRun(window_start=now - timedelta(days=7), window_end=now, formula_version="test"),
        [SnapshotScore(post_id, Decimal(1))],
        [SnapshotScore(1, Decimal(1))],
        [],
    )
    catalog = SqlSeedCatalog(session)
    service = RandomDishService(session, config=RandomDishConfig(), catalog=catalog)
    blocked = frozenset({2})
    assert service.choose_random_dish(1, excluded_user_ids=blocked).state == "EMPTY"
    session.execute(text("UPDATE dishes SET is_seed=true WHERE id=1"))
    assert catalog.list_seed_dishes(40, run_id=run.id, excluded_user_ids=frozenset()) == []
    guest = service.choose_random_dish(None, excluded_user_ids=frozenset())
    assert guest.reason == "Món đang được quan tâm"
    result = service.choose_random_dish(1, excluded_user_ids=blocked)
    assert result.dish and result.dish.dish_id == 1
    assert result.reason == "Món gợi ý từ danh mục"
