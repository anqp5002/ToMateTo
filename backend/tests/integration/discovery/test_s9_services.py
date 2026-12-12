"""S9 discovery behavior on PostgreSQL and the common repository."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.service_kit.domain_errors import ValidationError
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.business.discovery.search_service import DiscoverySearchService
from tomateto.services.discovery.business.discovery.trending_service import (
    TrendingJobSkippedError,
    TrendingService,
)
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository


def test_search_validation_empty_and_normalized_dish(db_session: Session) -> None:
    dish = insert_dish(db_session.connection(), name="Phở S9 unique")
    db_session.execute(
        text("UPDATE dishes SET name_normalized='pho s9 unique' WHERE id=:id"), {"id": dish}
    )
    service = DiscoverySearchService(SearchRepository(db_session))
    with pytest.raises(ValidationError):
        service.search("a", PageRequest(), None, excluded_user_ids=frozenset())
    result = service.search("pho s9 unique", PageRequest(), None, excluded_user_ids=frozenset())
    assert [item.item_id for item in result.items] == [dish]
    empty = service.search("nothing exists s9", PageRequest(), None, excluded_user_ids=frozenset())
    assert not empty.items and not empty.has_next


def test_trending_waiting_then_published(db_session: Session) -> None:
    now = datetime.now(tz=UTC)
    owner = insert_user(db_session.connection())
    dish = insert_dish(db_session.connection())
    insert_post(
        db_session.connection(), user_id=owner, dish_id=dish, created_at=now - timedelta(days=1)
    )
    service = TrendingService(db_session)
    assert (
        service.get_trending(PageRequest(), owner, excluded_user_ids=frozenset()).state == "WAITING"
    )
    assert service.refresh_trending_snapshot(now) == 2
    result = service.get_trending(PageRequest(), owner, excluded_user_ids=frozenset())
    assert result.state == "READY"
    assert [item.dish_id for item in result.page.items] == [dish]
    with pytest.raises(TrendingJobSkippedError):
        service.refresh_trending_snapshot(now)


def test_trending_cursor_remains_on_original_published_run(db_session: Session) -> None:
    now = datetime.now(tz=UTC)
    owner = insert_user(db_session.connection())
    for _ in range(2):
        insert_post(db_session.connection(), user_id=owner, created_at=now - timedelta(days=1))
    service = TrendingService(db_session)
    service.refresh_trending_snapshot(now)
    first = service.get_trending(PageRequest(first=1), owner, excluded_user_ids=frozenset())
    assert first.page.has_next and first.page.next_cursor is not None
    first_id = first.page.items[0].dish_id
    service.refresh_trending_snapshot(now + timedelta(minutes=15))
    second = service.get_trending(
        PageRequest(first=1, after=first.page.next_cursor), owner, excluded_user_ids=frozenset()
    )
    assert len(second.page.items) == 1
    assert second.page.items[0].dish_id != first_id


def test_trending_rejects_cursor_for_a_different_viewer(db_session: Session) -> None:
    now = datetime.now(tz=UTC)
    owner = insert_user(db_session.connection())
    other = insert_user(db_session.connection())
    insert_post(db_session.connection(), user_id=owner, created_at=now - timedelta(days=1))
    service = TrendingService(db_session)
    service.refresh_trending_snapshot(now)
    page = service.get_trending(PageRequest(first=1), owner, excluded_user_ids=frozenset()).page
    assert page.next_cursor is not None
    with pytest.raises(ValidationError) as error:
        service.get_trending(
            PageRequest(first=1, after=page.next_cursor), other, excluded_user_ids=frozenset()
        )
    assert error.value.field_errors[0].code == "CURSOR_INVALID"


def test_trending_counts_distinct_saves_and_ignores_hidden_posts(db_session: Session) -> None:
    from decimal import Decimal

    from sqlalchemy import select

    from tomateto.services.discovery.domain.discovery.trending import (
        TrendingDishSnapshot,
        TrendingPostSnapshot,
    )

    now = datetime.now(tz=UTC)
    author = insert_user(db_session.connection())
    liker1 = insert_user(db_session.connection())
    liker2 = insert_user(db_session.connection())
    saver = insert_user(db_session.connection())
    dish = insert_dish(db_session.connection())
    post = insert_post(
        db_session.connection(), user_id=author, dish_id=dish, created_at=now - timedelta(days=1)
    )
    hidden_post = insert_post(
        db_session.connection(),
        user_id=author,
        dish_id=dish,
        is_hidden=True,
        created_at=now - timedelta(days=1),
    )
    for liker in (liker1, liker2):
        db_session.execute(
            text("INSERT INTO likes(user_id, post_id, created_at) VALUES (:u, :p, :t)"),
            {"u": liker, "p": post, "t": now - timedelta(hours=1)},
        )
    for name in ("first", "second"):
        collection = db_session.scalar(
            text(
                "INSERT INTO collections(user_id, name, name_normalized)"
                " VALUES (:u, :n, :n) RETURNING id"
            ),
            {"u": saver, "n": name},
        )
        db_session.execute(
            text(
                "INSERT INTO collection_items(collection_id, post_id, added_at) VALUES (:c, :p, :t)"
            ),
            {"c": collection, "p": post, "t": now - timedelta(hours=1)},
        )
    TrendingService(db_session).refresh_trending_snapshot(now)
    post_score = db_session.scalar(
        select(TrendingPostSnapshot.score).where(TrendingPostSnapshot.post_id == post)
    )
    dish_score = db_session.scalar(
        select(TrendingDishSnapshot.score).where(TrendingDishSnapshot.dish_id == dish)
    )
    hidden_score = db_session.scalar(
        select(TrendingPostSnapshot.score).where(TrendingPostSnapshot.post_id == hidden_post)
    )
    assert post_score == Decimal(3)
    assert dish_score == Decimal(4)
    assert hidden_score is None


def test_two_trending_publications_same_time_have_one_winner(db_engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    now = datetime.now(tz=UTC)
    with factory.begin() as session:
        owner = insert_user(session.connection())
        dish = insert_dish(session.connection())
        post = insert_post(
            session.connection(), user_id=owner, dish_id=dish, created_at=now - timedelta(days=1)
        )
    barrier = Barrier(2)

    def publish() -> str:
        with factory() as session:
            barrier.wait(timeout=10)
            try:
                TrendingService(session).refresh_trending_snapshot(now)
                return "SUCCESS"
            except TrendingJobSkippedError:
                return "SKIPPED"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            states = list(executor.map(lambda _: publish(), range(2)))
        assert sorted(states) == ["SKIPPED", "SUCCESS"]
        with factory() as session:
            count = session.scalar(
                text("SELECT count(*) FROM trending_runs WHERE window_end = :end_at"),
                {"end_at": now},
            )
            assert count == 1
    finally:
        with factory.begin() as session:
            session.execute(
                text("DELETE FROM trending_runs WHERE window_end = :end_at"), {"end_at": now}
            )
            session.execute(text("DELETE FROM posts WHERE id = :id"), {"id": post})
            session.execute(text("DELETE FROM dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})


def test_load_restaurant_details_uses_only_requested_ids(db_session: Session) -> None:
    from tomateto.services.discovery.dataaccess.discovery.search_details import (
        SearchDetailsRepository,
    )

    first = db_session.scalar(
        text("INSERT INTO restaurants(name, name_normalized) VALUES (:name, :name) RETURNING id"),
        {"name": "Quán kiểm thử một"},
    )
    second = db_session.scalar(
        text("INSERT INTO restaurants(name, name_normalized) VALUES (:name, :name) RETURNING id"),
        {"name": "Quán kiểm thử hai"},
    )
    repo = SearchDetailsRepository(db_session)
    assert repo.list_restaurants([]) == {}
    selected = repo.list_restaurants([first])
    assert set(selected) == {first}
    assert selected[first].name == "Quán kiểm thử một"
    assert second not in selected
