"""Test discovery persistence using the shared DDL and PostgreSQL fixture."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.dataaccess.discovery.trending_repository import (
    SnapshotScore,
    TrendingSnapshotRepository,
)
from tomateto.services.discovery.domain.discovery.trending import (
    TrendingDishSnapshot,
    TrendingPostSnapshot,
    TrendingRun,
    TrendingTagSnapshot,
)


def test_publish_and_find_snapshot_groups(db_session: Session) -> None:
    user = insert_user(db_session.connection())
    dish = insert_dish(db_session.connection())
    post = insert_post(db_session.connection(), user_id=user, dish_id=dish)
    tag = db_session.scalar(
        text("INSERT INTO tags (name, name_normalized) VALUES (:n, :n) RETURNING id"),
        {"n": f"test-{post}"},
    )
    now = datetime.now(tz=UTC)
    repo = TrendingSnapshotRepository(db_session)
    run = repo.publish(
        TrendingRun(window_start=now - timedelta(days=7), window_end=now, formula_version="test"),
        [SnapshotScore(post, Decimal("3"))],
        [SnapshotScore(dish, Decimal("2"))],
        [SnapshotScore(tag, Decimal("1"))],
    )
    assert repo.find_run(run.id) is not None
    for model in (TrendingPostSnapshot, TrendingDishSnapshot, TrendingTagSnapshot):
        count = db_session.scalar(
            select(func.count()).select_from(model).where(model.run_id == run.id)
        )
        assert count == 1
    assert (
        repo.list_dishes(run.id, PageRequest(first=1), user, excluded_user_ids=frozenset())
        .items[0]
        .dish_id
        == dish
    )


def test_search_excludes_blocked_before_page_limit(db_session: Session) -> None:
    blocked = insert_user(db_session.connection())
    visible = insert_user(db_session.connection())
    dish = insert_dish(db_session.connection(), name="Pho unique s8")
    insert_post(db_session.connection(), user_id=blocked, dish_id=dish)
    visible_post = insert_post(db_session.connection(), user_id=visible, dish_id=dish)
    result = SearchRepository(db_session).search(
        "Pho unique s8",
        PageRequest(first=1),
        visible,
        type_filter="POST",
        excluded_user_ids=frozenset({blocked}),
    )
    assert [hit.item_id for hit in result.items] == [visible_post]


def test_search_pages_keep_rank_and_query_scope(db_session: Session) -> None:
    import pytest

    from tomateto.service_kit.domain_errors import ValidationError

    insert_dish(db_session.connection(), name="Pho paging one")
    insert_dish(db_session.connection(), name="Pho paging two")
    repo = SearchRepository(db_session)
    first = repo.search(
        "pho paging", PageRequest(first=1), type_filter="DISH", excluded_user_ids=frozenset()
    )
    assert first.has_next and first.next_cursor is not None
    second = repo.search(
        "pho paging",
        PageRequest(first=1, after=first.next_cursor),
        type_filter="DISH",
        excluded_user_ids=frozenset(),
    )
    assert len(second.items) == 1
    assert first.items[0].item_id != second.items[0].item_id
    with pytest.raises(ValidationError):
        repo.search(
            "different",
            PageRequest(first=1, after=first.next_cursor),
            type_filter="DISH",
            excluded_user_ids=frozenset(),
        )


def test_trending_filters_blocked_before_limit(db_session: Session) -> None:
    blocked = insert_user(db_session.connection())
    visible = insert_user(db_session.connection())
    hidden_dish = insert_dish(db_session.connection())
    visible_dish = insert_dish(db_session.connection())
    blocked_post = insert_post(db_session.connection(), user_id=blocked, dish_id=hidden_dish)
    visible_post = insert_post(db_session.connection(), user_id=visible, dish_id=visible_dish)
    now = datetime.now(tz=UTC)
    repo = TrendingSnapshotRepository(db_session)
    run = repo.publish(
        TrendingRun(window_start=now - timedelta(days=7), window_end=now, formula_version="test"),
        [SnapshotScore(blocked_post, Decimal("10")), SnapshotScore(visible_post, Decimal("5"))],
        [SnapshotScore(hidden_dish, Decimal("10")), SnapshotScore(visible_dish, Decimal("5"))],
        [],
    )
    page = repo.list_dishes(
        run.id, PageRequest(first=1), visible, excluded_user_ids=frozenset({blocked})
    )
    assert [dish.dish_id for dish in page.items] == [visible_dish]


def test_publish_can_roll_back_as_one_transaction(db_session: Session) -> None:
    now = datetime.now(tz=UTC)
    savepoint = db_session.begin_nested()
    run = TrendingSnapshotRepository(db_session).publish(
        TrendingRun(
            window_start=now - timedelta(days=7), window_end=now, formula_version="rollback"
        ),
        [],
        [],
        [],
    )
    run_id = run.id
    savepoint.rollback()
    assert db_session.get(TrendingRun, run_id) is None
