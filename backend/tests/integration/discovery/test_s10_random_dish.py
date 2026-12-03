"""UC-17 checks the pool against real PostgreSQL fixtures."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session, sessionmaker
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.business.discovery.random_dish import RandomDishConfig, RandomDishService
from tomateto.business.identity.config import IdentityConfig
from tomateto.dataaccess.discovery.trending_repository import (
    SnapshotScore,
    TrendingSnapshotRepository,
)
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.domain.discovery.trending import TrendingRun
from tomateto.main import app


def _seed(connection: Connection, ids: list[int]) -> None:
    connection.execute(text("UPDATE dishes SET is_seed = TRUE WHERE id = ANY(:ids)"), {"ids": ids})


def _publish(session: Session, post_ids: list[int], dish_ids: list[int]) -> None:
    now = datetime.now(tz=UTC)
    TrendingSnapshotRepository(session).publish(
        TrendingRun(window_start=now - timedelta(days=7), window_end=now, formula_version="test"),
        [SnapshotScore(post_id, Decimal(index + 1)) for index, post_id in enumerate(post_ids)],
        [SnapshotScore(dish_id, Decimal(index + 1)) for index, dish_id in enumerate(dish_ids)],
        [],
    )


@pytest.mark.parametrize(
    "add_ineligible_dish",
    [
        pytest.param(False, id="S10-TC-BE-1702-empty"),
        pytest.param(True, id="S10-TC-BE-1702-ineligible"),
    ],
)
def test_empty_pool_is_a_normal_graphql_response(
    db_connection: Connection,
    identity_config: IdentityConfig,
    monkeypatch: MonkeyPatch,
    add_ineligible_dish: bool,
) -> None:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    # A non-seed dish without a run is ineligible for both sources.
    if add_ineligible_dish:
        insert_dish(db_connection)
    factory = sessionmaker(
        bind=db_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    with TestClient(app) as client:
        app.state.graphql_session_factory = factory
        response = client.post(
            "/graphql", json={"query": "{ randomDish { state reason dish { id } } }"}
        )

    assert response.status_code == 200
    assert response.json() == {
        "data": {"randomDish": {"state": "EMPTY", "reason": None, "dish": None}}
    }


@pytest.mark.parametrize(
    "overlap_ranks",
    [
        pytest.param((59, 58), id="S10-TC-BE-1701-overlap-inside-pool"),
        pytest.param((0, 1), id="S10-TC-BE-1701-overlap-below-read-limit"),
    ],
)
def test_pool_includes_each_dish_only_once_and_preserves_the_source_quotas(
    db_connection: Connection, db_session: Session, overlap_ranks: tuple[int, int]
) -> None:
    owner = insert_user(db_connection)
    trending = [insert_dish(db_connection) for _ in range(60)]
    seed = [insert_dish(db_connection) for _ in range(40)]
    # These dishes are eligible in both tables and sort before every seed-only dish.
    _seed(db_connection, seed + [trending[rank] for rank in overlap_ranks])
    posts = [insert_post(db_connection, user_id=owner, dish_id=item) for item in trending]
    _publish(db_session, posts, trending)

    def pick(index: int) -> tuple[int, str | None]:
        def choose(size: int) -> int:
            assert size == 40
            return index

        service = RandomDishService(db_session, config=RandomDishConfig(), choose_index=choose)
        chosen = service.choose_random_dish(None, excluded_user_ids=frozenset())
        assert chosen.dish is not None
        return chosen.dish.dish_id, chosen.reason

    picked = [pick(index) for index in range(40)]
    assert len({dish_id for dish_id, _ in picked}) == 40
    assert picked == [
        *((dish, "Món đang được quan tâm") for dish in reversed(trending[-28:])),
        *((dish, "Món gợi ý từ danh mục") for dish in seed[:12]),
    ]


@pytest.mark.parametrize("rng_seed", [pytest.param(44, id="S10-TC-BE-1703-fixed-seed")])
def test_restarting_rng_reproduces_the_same_draws(
    db_connection: Connection, db_session: Session, rng_seed: int
) -> None:
    owner = insert_user(db_connection)
    dishes = [insert_dish(db_connection) for _ in range(5)]
    _seed(db_connection, dishes)
    post = insert_post(db_connection, user_id=owner, dish_id=dishes[0])
    _publish(db_session, [post], dishes[:1])

    def draw_sequence() -> list[int]:
        rng = Random(rng_seed)  # noqa: S311 - reproducible draws in this test only
        service = RandomDishService(
            db_session, config=RandomDishConfig(), choose_index=rng.randrange
        )
        drawn = []
        for _ in range(8):
            result = service.choose_random_dish(None, excluded_user_ids=frozenset())
            assert result.dish is not None
            drawn.append(result.dish.dish_id)
        return drawn

    first = draw_sequence()
    assert len(set(first)) > 1
    assert first == draw_sequence()


def test_pool_refills_from_seed_and_keeps_hidden_and_blocked_posts_out(
    db_connection: Connection, db_session: Session
) -> None:
    viewer = insert_user(db_connection)
    blocked_author = insert_user(db_connection)
    db_connection.execute(
        text("INSERT INTO user_blocks(blocker_id, blocked_id) VALUES (:author, :viewer)"),
        {"author": blocked_author, "viewer": viewer},
    )
    allowed = insert_dish(db_connection)
    hidden = insert_dish(db_connection)
    blocked = insert_dish(db_connection)
    seed = [insert_dish(db_connection) for _ in range(40)]
    _seed(db_connection, seed + [allowed])
    _publish(
        db_session,
        [
            insert_post(db_connection, user_id=viewer, dish_id=allowed),
            insert_post(db_connection, user_id=viewer, dish_id=hidden, is_hidden=True),
            insert_post(db_connection, user_id=blocked_author, dish_id=blocked),
        ],
        [allowed, hidden, blocked],
    )
    excluded = frozenset(BlockRepository(db_session).list_blocked_user_ids(viewer))

    def pick(index: int) -> tuple[int, str | None]:
        service = RandomDishService(
            db_session, config=RandomDishConfig(), choose_index=lambda _: index
        )
        result = service.choose_random_dish(viewer, excluded_user_ids=excluded)
        assert result.dish is not None
        return result.dish.dish_id, result.reason

    assert [pick(index) for index in (0, 1, 39)] == [
        (allowed, "Món đang được quan tâm"),
        (seed[0], "Món gợi ý từ danh mục"),
        (seed[38], "Món gợi ý từ danh mục"),
    ]
