"""Idempotent consumer maintaining Social's `author_posts` read model."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, accept_projection_event, handle_once
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository

SOCIAL_CONSUMER: Final[str] = "social"
AUTHOR_POST_EVENT_TYPES: Final[set[str]] = {"PostCreated", "PostUpdated", "PostDeleted"}


def _parse_iso_datetime(raw: object) -> datetime:
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, str):
        normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
        dt = datetime.fromisoformat(normalized)
    else:
        raise ValueError(f"Invalid ISO datetime value: {raw!r}")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _apply_author_post_event(session: Session, event: Event) -> None:
    repo = AuthorPostRepository(session)
    data = event.data
    post_id = int(data["postId"])
    if not accept_projection_event(
        session,
        event,
        consumer=SOCIAL_CONSUMER,
        resource=f"post:{post_id}",
        deleted=event.type == "PostDeleted",
    ):
        return
    if event.type in {"PostCreated", "PostUpdated"}:
        repo.upsert(
            post_id=post_id,
            author_id=int(data["authorId"]),
            dish_id=int(data["dishId"]),
            dish_name=str(data["dishName"]),
            caption=str(data["caption"]) if data.get("caption") is not None else None,
            first_image_url=(
                str(data["firstImageUrl"]) if data.get("firstImageUrl") is not None else None
            ),
            is_hidden=bool(data["isHidden"]),
            created_at=_parse_iso_datetime(data["createdAt"]),
            updated_at=event.occurred_at,
        )
    elif event.type == "PostDeleted":
        repo.delete_post(post_id)


def handle_author_post_event(session: Session, event: Event) -> bool:
    """Apply `PostCreated`/`PostUpdated`/`PostDeleted` once for consumer `social`."""
    if event.type not in AUTHOR_POST_EVENT_TYPES:
        return False
    return handle_once(session, event, _apply_author_post_event, consumer=SOCIAL_CONSUMER)


def register_author_post_consumers(bus: EventBus) -> None:
    """Subscribe `handle_author_post_event` to `PostCreated`/`PostUpdated`/`PostDeleted`."""

    def _handler(session: Session, event: Event) -> None:
        handle_author_post_event(session, event)

    bus.subscribe(set(AUTHOR_POST_EVENT_TYPES), _handler)
