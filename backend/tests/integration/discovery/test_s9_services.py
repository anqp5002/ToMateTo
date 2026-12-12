"""S9 discovery behavior on PostgreSQL read models (`0002`)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.service_kit.errors import ValidationError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.trending_service import (
    TrendingJobSkippedError,
    TrendingService,
)
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.domain.trending import TrendingDishSnapshot, TrendingPostSnapshot


def _seed_post(
    session: Session,
    *,
    post_id: int,
    author_id: int,
    dish_id: int,
    dish_name: str = "Món S9",
    is_hidden: bool = False,
    created_at: datetime | None = None,
) -> None:
    ts = created_at or datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(dish_id, dish_name, updated_at=ts)
    rm.upsert_search_document(
        post_id=post_id,
        author_id=author_id,
        dish_id=dish_id,
        dish_name=dish_name,
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=is_hidden,
        created_at=ts,
        updated_at=ts,
    )


def test_search_validation_empty_and_normalized_dish(session: Session) -> None:
    rm = ReadModelRepository(session)
    rm.upsert_dish(110, "Phở S9 unique", updated_at=datetime.now(tz=UTC))
    service = DiscoverySearchService(SearchRepository(session))
    with pytest.raises(ValidationError):
        service.search("a", PageRequest(), None, excluded_user_ids=frozenset())
    result = service.search("pho s9 unique", PageRequest(), None, excluded_user_ids=frozenset())
    assert [item.item_id for item in result.items] == [110]
    empty = service.search("nothing exists s9", PageRequest(), None, excluded_user_ids=frozenset())
    assert not empty.items and not empty.has_next


def test_trending_waiting_then_published(session: Session) -> None:
    now = datetime.now(tz=UTC)
    conn = session.connection()
    owner = insert_user(conn)
    dish = insert_dish(conn, name="Món S9")
    post = insert_post(conn, user_id=owner, dish_id=dish, created_at=now - timedelta(days=1))
    _seed_post(
        session, post_id=post, author_id=owner, dish_id=dish, created_at=now - timedelta(days=1)
    )
    service = TrendingService(session)
    assert (
        service.get_trending(PageRequest(), owner, excluded_user_ids=frozenset()).state == "WAITING"
    )
    assert service.refresh_trending_snapshot(now) == 2
    result = service.get_trending(PageRequest(), owner, excluded_user_ids=frozenset())
    assert result.state == "READY"
    assert [item.dish_id for item in result.page.items] == [dish]
    with pytest.raises(TrendingJobSkippedError):
        service.refresh_trending_snapshot(now)


def test_trending_cursor_remains_on_original_published_run(session: Session) -> None:
    now = datetime.now(tz=UTC)
    conn = session.connection()
    owner = insert_user(conn)
    for idx in range(2):
        dish = insert_dish(conn, name=f"Món {idx}")
        post = insert_post(conn, user_id=owner, dish_id=dish, created_at=now - timedelta(days=1))
        _seed_post(
            session,
            post_id=post,
            author_id=owner,
            dish_id=dish,
            dish_name=f"Món {idx}",
            created_at=now - timedelta(days=1),
        )
    service = TrendingService(session)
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


def test_trending_rejects_cursor_for_a_different_viewer(session: Session) -> None:
    now = datetime.now(tz=UTC)
    conn = session.connection()
    owner = insert_user(conn)
    other = insert_user(conn)
    dish = insert_dish(conn)
    post = insert_post(conn, user_id=owner, dish_id=dish, created_at=now - timedelta(days=1))
    _seed_post(
        session, post_id=post, author_id=owner, dish_id=dish, created_at=now - timedelta(days=1)
    )
    service = TrendingService(session)
    service.refresh_trending_snapshot(now)
    page = service.get_trending(PageRequest(first=1), owner, excluded_user_ids=frozenset()).page
    assert page.next_cursor is not None
    with pytest.raises(ValidationError) as error:
        service.get_trending(
            PageRequest(first=1, after=page.next_cursor), other, excluded_user_ids=frozenset()
        )
    assert error.value.field_errors[0].code == "CURSOR_INVALID"


def test_trending_counts_distinct_saves_and_ignores_hidden_posts(session: Session) -> None:
    now = datetime.now(tz=UTC)
    conn = session.connection()
    author = insert_user(conn)
    liker1 = insert_user(conn)
    liker2 = insert_user(conn)
    saver = insert_user(conn)
    dish = insert_dish(conn)
    post = insert_post(conn, user_id=author, dish_id=dish, created_at=now - timedelta(days=1))
    hidden_post = insert_post(
        conn, user_id=author, dish_id=dish, is_hidden=True, created_at=now - timedelta(days=1)
    )
    _seed_post(
        session,
        post_id=post,
        author_id=author,
        dish_id=dish,
        created_at=now - timedelta(days=1),
    )
    _seed_post(
        session,
        post_id=hidden_post,
        author_id=author,
        dish_id=dish,
        is_hidden=True,
        created_at=now - timedelta(days=1),
    )
    rm = ReadModelRepository(session)
    for liker in (liker1, liker2):
        rm.record_engagement(post, liker, "LIKE", now - timedelta(hours=1))
    # Multiple saves by the same user count once for trending.
    rm.record_engagement(post, saver, "SAVE", now - timedelta(hours=1))
    rm.record_engagement(post, saver, "SAVE", now - timedelta(minutes=30))

    TrendingService(session).refresh_trending_snapshot(now)
    post_score = session.scalar(
        select(TrendingPostSnapshot.score).where(TrendingPostSnapshot.post_id == post)
    )
    dish_score = session.scalar(
        select(TrendingDishSnapshot.score).where(TrendingDishSnapshot.dish_id == dish)
    )
    hidden_score = session.scalar(
        select(TrendingPostSnapshot.score).where(TrendingPostSnapshot.post_id == hidden_post)
    )
    assert post_score == Decimal(3)
    assert dish_score == Decimal(4)
    assert hidden_score is None


def test_two_trending_publications_same_time_have_one_winner(engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime.now(tz=UTC)
    with factory.begin() as session:
        owner = insert_user(session.connection())
        dish = insert_dish(session.connection())
        post = insert_post(
            session.connection(), user_id=owner, dish_id=dish, created_at=now - timedelta(days=1)
        )
        _seed_post(
            session,
            post_id=post,
            author_id=owner,
            dish_id=dish,
            created_at=now - timedelta(days=1),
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
            session.execute(text("DELETE FROM search_documents WHERE post_id = :id"), {"id": post})
            session.execute(text("DELETE FROM rm_dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM posts WHERE id = :id"), {"id": post})
            session.execute(text("DELETE FROM dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})


def test_load_restaurant_details_uses_only_requested_ids(session: Session) -> None:
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_restaurant(501, "Quán kiểm thử một", None, None, None, updated_at=now)
    rm.upsert_restaurant(502, "Quán kiểm thử hai", None, None, None, updated_at=now)
    repo = SearchDetailsRepository(session)
    assert repo.list_restaurants([]) == {}
    selected = repo.list_restaurants([501])
    assert set(selected) == {501}
    assert selected[501].name == "Quán kiểm thử một"
    assert 502 not in selected
