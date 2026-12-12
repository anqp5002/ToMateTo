"""Test discovery persistence using Alembic `0002` read models and PostgreSQL."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.service_kit.errors import ValidationError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.dataaccess.trending_repository import (
    SnapshotScore,
    TrendingSnapshotRepository,
)
from tomateto.services.discovery.domain.trending import (
    TrendingDishSnapshot,
    TrendingPostSnapshot,
    TrendingRun,
    TrendingTagSnapshot,
)


def _seed_doc(
    session: Session,
    *,
    post_id: int,
    author_id: int,
    dish_id: int,
    dish_name: str,
    caption: str | None = None,
    is_hidden: bool = False,
) -> None:
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(dish_id, dish_name, updated_at=now)
    rm.upsert_search_document(
        post_id=post_id,
        author_id=author_id,
        dish_id=dish_id,
        dish_name=dish_name,
        caption=caption,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=is_hidden,
        created_at=now,
        updated_at=now,
    )


def test_publish_and_find_snapshot_groups(session: Session) -> None:
    conn = session.connection()
    user = insert_user(conn)
    dish = insert_dish(conn, name="Phở snapshot")
    post = insert_post(conn, user_id=user, dish_id=dish)
    tag = session.scalar(
        text("INSERT INTO tags (name, name_normalized) VALUES (:n, :n) RETURNING id"),
        {"n": f"test-{post}"},
    )
    assert tag is not None
    _seed_doc(session, post_id=post, author_id=user, dish_id=dish, dish_name="Phở snapshot")
    now = datetime.now(tz=UTC)
    repo = TrendingSnapshotRepository(session)
    run = repo.publish(
        TrendingRun(window_start=now - timedelta(days=7), window_end=now, formula_version="test"),
        [SnapshotScore(post, Decimal("3"))],
        [SnapshotScore(dish, Decimal("2"))],
        [SnapshotScore(tag, Decimal("1"))],
    )
    assert repo.find_run(run.id) is not None
    for model in (TrendingPostSnapshot, TrendingDishSnapshot, TrendingTagSnapshot):
        count = session.scalar(
            select(func.count()).select_from(model).where(model.run_id == run.id)
        )
        assert count == 1
    assert (
        repo.list_dishes(run.id, PageRequest(first=1), user, excluded_user_ids=frozenset())
        .items[0]
        .dish_id
        == dish
    )


def test_search_excludes_blocked_before_page_limit(session: Session) -> None:
    blocked = 1
    visible = 2
    dish = 102
    _seed_doc(session, post_id=202, author_id=blocked, dish_id=dish, dish_name="Pho unique s8")
    _seed_doc(session, post_id=203, author_id=visible, dish_id=dish, dish_name="Pho unique s8")
    result = SearchRepository(session).search(
        "Pho unique s8",
        PageRequest(first=1),
        visible,
        type_filter="POST",
        excluded_user_ids=frozenset({blocked}),
    )
    assert [hit.item_id for hit in result.items] == [203]


def test_search_pages_keep_rank_and_query_scope(session: Session) -> None:
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(103, "Pho paging one", updated_at=now)
    rm.upsert_dish(104, "Pho paging two", updated_at=now)
    repo = SearchRepository(session)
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


def test_trending_filters_blocked_before_limit(session: Session) -> None:
    conn = session.connection()
    blocked = insert_user(conn)
    visible = insert_user(conn)
    hidden_dish = insert_dish(conn, name="Hidden dish")
    visible_dish = insert_dish(conn, name="Visible dish")
    blocked_post = insert_post(conn, user_id=blocked, dish_id=hidden_dish)
    visible_post = insert_post(conn, user_id=visible, dish_id=visible_dish)
    _seed_doc(
        session,
        post_id=blocked_post,
        author_id=blocked,
        dish_id=hidden_dish,
        dish_name="Hidden dish",
    )
    _seed_doc(
        session,
        post_id=visible_post,
        author_id=visible,
        dish_id=visible_dish,
        dish_name="Visible dish",
    )
    now = datetime.now(tz=UTC)
    repo = TrendingSnapshotRepository(session)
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


def test_publish_can_roll_back_as_one_transaction(session: Session) -> None:
    now = datetime.now(tz=UTC)
    savepoint = session.begin_nested()
    run = TrendingSnapshotRepository(session).publish(
        TrendingRun(
            window_start=now - timedelta(days=7), window_end=now, formula_version="rollback"
        ),
        [],
        [],
        [],
    )
    run_id = run.id
    savepoint.rollback()
    assert session.get(TrendingRun, run_id) is None
