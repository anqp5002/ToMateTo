"""Idempotent `UserProfileUpdated` consumer maintaining `profile_media_grants`."""

from __future__ import annotations

import logging
from typing import Final
from uuid import UUID

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, handle_once
from tomateto.services.content.dataaccess.profile_media_grants_repo import (
    ProfileMediaGrantsRepository,
)

CONSUMER_NAME: Final[str] = "content"
logger = logging.getLogger(__name__)


def _parse_optional_uuid(raw: object) -> UUID | None:
    if raw is None:
        return None
    if isinstance(raw, UUID):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return UUID(raw.strip())
    except ValueError:
        logger.warning("content_consumer_non_uuid_media_id", extra={"media_id": raw})
        return None


def _apply_user_profile_updated(session: Session, event: Event) -> None:
    data = event.data
    user_id = int(data["userId"])
    avatar_media_id = _parse_optional_uuid(data.get("avatarMediaId"))
    cover_media_id = _parse_optional_uuid(data.get("coverMediaId"))
    raw_fields = data.get("publicProfileFields") or []
    public_fields = [str(item) for item in raw_fields]

    ProfileMediaGrantsRepository(session).upsert_user_grants(
        user_id=user_id,
        avatar_media_id=avatar_media_id,
        cover_media_id=cover_media_id,
        public_profile_fields=public_fields,
        updated_at=event.occurred_at,
    )


def handle_user_profile_updated(session: Session, event: Event) -> bool:
    """Process `UserProfileUpdated` idempotently via `processed_events`."""
    if event.type != "UserProfileUpdated":
        return False
    return handle_once(
        session,
        event,
        _apply_user_profile_updated,
        consumer=CONSUMER_NAME,
    )


def _on_user_profile_updated(session: Session, event: Event) -> None:
    handle_user_profile_updated(session, event)


def register_consumers(bus: EventBus) -> None:
    """Register all Content event handlers on an `EventBus`."""
    bus.subscribe({"UserProfileUpdated"}, _on_user_profile_updated)
