"""Integration tests for Notification `PostLiked` consumer and `DeviceRepository`."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.integration.social._helpers import sync_sequences
from tests.support.factories import insert_post, insert_user
from tomateto.service_kit.events import Event
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.testing import InMemoryBus
from tomateto.services.notification.consumers.post_liked import (
    handle_post_liked,
    register_notification_consumers,
)
from tomateto.services.notification.dataaccess.device_repository import DeviceRepository
from tomateto.services.notification.dataaccess.notification_repository import (
    NotificationRepository,
)
from tomateto.services.notification.domain.notification import NotificationType
from tomateto.services.notification.domain.user_device import UserDevice


def test_post_liked_consumer_is_idempotent_and_skips_self_or_unlike(
    session: Session,  # noqa: F811
) -> None:
    """`PostLiked` creates 1 notification, skips duplicates/self-like/unlike."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    bus = InMemoryBus()
    register_notification_consumers(bus)
    repo = NotificationRepository(session)

    like_event = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=datetime(2026, 12, 8, 10, 0, tzinfo=UTC),
        producer="social",
        data={
            "postId": str(post_id),
            "likerId": str(liker_id),
            "authorId": str(author_id),
            "liked": True,
        },
    )
    bus.deliver(session, like_event)
    # Duplicate delivery -> ignored via `handle_once(..., consumer="notification")`
    assert handle_post_liked(session, like_event) is False

    page = repo.list_by_user(author_id, PageRequest.default())
    assert len(page.items) == 1
    assert page.items[0].type is NotificationType.LIKE
    assert page.items[0].actor_id == liker_id
    assert page.items[0].post_id == post_id

    # Self-like -> 0 notifications added
    self_like = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=datetime(2026, 12, 8, 10, 1, tzinfo=UTC),
        producer="social",
        data={
            "postId": str(post_id),
            "likerId": str(author_id),
            "authorId": str(author_id),
            "liked": True,
        },
    )
    bus.deliver(session, self_like)

    # Unlike -> 0 notifications added
    unlike = Event(
        id=uuid4(),
        type="PostLiked",
        version=1,
        occurred_at=datetime(2026, 12, 8, 10, 2, tzinfo=UTC),
        producer="social",
        data={
            "postId": str(post_id),
            "likerId": str(liker_id),
            "authorId": str(author_id),
            "liked": False,
        },
    )
    bus.deliver(session, unlike)

    total_notifs = session.scalar(
        text("SELECT count(*) FROM notifications WHERE user_id = :u"),
        {"u": author_id},
    )
    assert int(total_notifs or 0) == 1
    processed = session.scalar(
        text("SELECT count(*) FROM processed_events WHERE consumer = 'notification'")
    )
    assert int(processed or 0) == 3


def test_device_repository_ownership_in_notification_service(
    session: Session,  # noqa: F811
) -> None:
    """`DeviceRepository` and `UserDevice` work from `services.notification`."""
    sync_sequences(session)
    conn = session.connection()
    user_id = insert_user(conn)
    repo = DeviceRepository(session)
    token = secrets.token_hex(16)
    device = UserDevice(user_id=user_id, push_token=token, platform="android")
    repo.save(device)
    assert repo.list_by_user(user_id) == [device]

    with session.begin_nested(), pytest.raises(IntegrityError):
        repo.save(UserDevice(user_id=user_id, push_token=secrets.token_hex(8), platform="ios"))

    repo.remove(user_id, token)
    assert repo.list_by_user(user_id) == []
