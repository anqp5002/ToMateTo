"""Integration tests for Social's `author_posts` consumer (idempotency & lifecycle)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import DbUserProfileLookup, sync_sequences
from tests.support.factories import insert_post, insert_user
from tomateto.service_kit.events import Event
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.testing import InMemoryBus
from tomateto.services.social.business.profile_query_service import ProfileQueryService
from tomateto.services.social.consumers.author_posts import (
    handle_author_post_event,
    register_author_post_consumers,
)
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.dataaccess.report_repository import ReportRepository
from tomateto.services.social.domain.report import Report


def test_author_posts_consumer_lifecycle_and_idempotency(
    session: Session,  # noqa: F811
) -> None:
    """`PostCreated`/`PostUpdated`/`PostDeleted` update `author_posts` idempotently."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn, display_name="An")
    session.execute(
        text("UPDATE users SET public_profile_fields = '{displayName}' WHERE id = :id"),
        {"id": author_id},
    )

    bus = InMemoryBus()
    register_author_post_consumers(bus)
    repo = AuthorPostRepository(session)
    profile_service = ProfileQueryService(session, profiles=DbUserProfileLookup(session))

    created = Event(
        id=uuid4(),
        type="PostCreated",
        version=1,
        occurred_at=datetime(2026, 12, 8, 8, 0, tzinfo=UTC),
        producer="content",
        data={
            "postId": "9001",
            "authorId": str(author_id),
            "dishId": "1",
            "dishName": "Phở bò",
            "caption": "Nước dùng thanh",
            "tags": ["ha-noi"],
            "restaurant": None,
            "firstImageUrl": "/media/p9001",
            "isHidden": False,
            "createdAt": "2026-12-08T07:59:00Z",
        },
    )
    bus.deliver(session, created)
    # Re-deliver exact same event -> ignored by `handle_once(..., consumer="social")`
    assert handle_author_post_event(session, created) is False

    row = repo.find_visible(9001)
    assert row is not None
    assert row.dish_name == "Phở bò"
    assert row.caption == "Nước dùng thanh"
    assert row.first_image_url == "/media/p9001"
    assert profile_service.profile(author_id, None).post_count == 1
    page = profile_service.profile_posts(author_id, PageRequest.default(), None)
    assert [item.post_id for item in page.items] == [9001]

    # PostUpdated hides the post
    updated = Event(
        id=uuid4(),
        type="PostUpdated",
        version=1,
        occurred_at=datetime(2026, 12, 8, 8, 5, tzinfo=UTC),
        producer="content",
        data={
            "postId": "9001",
            "authorId": str(author_id),
            "dishId": "1",
            "dishName": "Phở bò tái",
            "caption": "Đã sửa",
            "tags": [],
            "restaurant": None,
            "firstImageUrl": None,
            "isHidden": True,
            "createdAt": "2026-12-08T07:59:00Z",
        },
    )
    bus.deliver(session, updated)
    assert handle_author_post_event(session, updated) is False
    assert repo.find_visible(9001) is None
    assert profile_service.profile(author_id, None).post_count == 0

    # PostDeleted cleans author_posts, likes, collection_items, and sets reports.post_id=NULL
    real_post_id = insert_post(conn, user_id=author_id)
    liker_id = insert_user(conn)
    repo.upsert(
        post_id=real_post_id,
        author_id=author_id,
        dish_id=1,
        dish_name="Bún chả",
        caption="Ngon",
        first_image_url=None,
        is_hidden=False,
        created_at=datetime(2026, 12, 8, 8, 10, tzinfo=UTC),
    )
    LikeRepository(session).set_state(liker_id, real_post_id, True)
    col_repo = CollectionRepository(session)
    col = col_repo.create_default(liker_id)
    col_repo.add_item(col.id, real_post_id)
    report = ReportRepository(session).insert(
        Report(
            reporter_id=liker_id,
            post_id=real_post_id,
            original_post_id=real_post_id,
            reason="spam",
            evidence_snapshot={"caption": "Ngon"},
        )
    )

    deleted = Event(
        id=uuid4(),
        type="PostDeleted",
        version=1,
        occurred_at=datetime(2026, 12, 8, 8, 15, tzinfo=UTC),
        producer="content",
        data={"postId": str(real_post_id)},
    )
    bus.deliver(session, deleted)
    assert handle_author_post_event(session, deleted) is False

    assert repo.find_visible(real_post_id) is None
    assert LikeRepository(session).count_by_post(real_post_id) == 0
    assert col_repo.count_items(col.id) == 0
    session.expire(report)
    assert report.post_id is None
    assert report.original_post_id == real_post_id

    processed_count = session.scalar(
        text("SELECT count(*) FROM processed_events WHERE consumer = 'social'")
    )
    assert int(processed_count or 0) == 3

    # Distinct event IDs bypass ordinary deduplication.
    late = replace(created, id=uuid4())
    bus.deliver(session, late)
    assert repo.find_visible(9001) is None
    bus.deliver(
        session, replace(created, id=uuid4(), data={**created.data, "postId": str(real_post_id)})
    )
    assert repo.find_visible(real_post_id) is None
