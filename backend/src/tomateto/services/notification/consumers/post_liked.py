"""Idempotent consumer creating `notifications` rows from `PostLiked` events."""

from __future__ import annotations

from typing import Final

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, handle_once
from tomateto.services.notification.dataaccess.notification_repository import NotificationRepository
from tomateto.services.notification.domain.notification import Notification, NotificationType

NOTIFICATION_CONSUMER: Final[str] = "notification"


def _apply_post_liked(session: Session, event: Event) -> None:
    data = event.data
    if not bool(data.get("liked")):
        return
    post_id = int(data["postId"])
    liker_id = int(data["likerId"])
    author_id = int(data["authorId"])
    if liker_id == author_id:
        return
    NotificationRepository(session).save(
        Notification(
            user_id=author_id,
            actor_id=liker_id,
            post_id=post_id,
            type=NotificationType.LIKE,
            created_at=event.occurred_at,
        )
    )


def handle_post_liked(session: Session, event: Event) -> bool:
    """Process `PostLiked` at most once for consumer `notification`."""
    if event.type != "PostLiked":
        return False
    return handle_once(session, event, _apply_post_liked, consumer=NOTIFICATION_CONSUMER)


def register_notification_consumers(bus: EventBus) -> None:
    """Subscribe Notification handlers onto `bus`."""

    def _handler(session: Session, event: Event) -> None:
        handle_post_liked(session, event)

    bus.subscribe({"PostLiked"}, _handler)
