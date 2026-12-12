"""Outbox event builders and publishers for the Identity service."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final
from uuid import UUID

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, publish

PRODUCER: Final[str] = "identity"
EVENT_VERSION: Final[int] = 1


def _require_non_empty(value: str, field_name: str) -> str:
    if not value:
        raise ValueError(f"{field_name} must not be empty.")
    return value


def _optional_str(value: str | UUID | None) -> str | None:
    if value is None:
        return None
    return str(value)


class IdentityEvents:
    """Contract v1 event payload builders and outbox publishers for Identity."""

    @staticmethod
    def build_user_registered(*, user_id: int | str, display_name: str) -> dict[str, Any]:
        """Build `data` for `UserRegistered` v1."""
        return {
            "userId": _require_non_empty(str(user_id), "userId"),
            "displayName": _require_non_empty(display_name, "displayName"),
        }

    @staticmethod
    def build_user_profile_updated(
        *,
        user_id: int | str,
        display_name: str,
        avatar_media_id: str | UUID | None = None,
        cover_media_id: str | UUID | None = None,
        avatar_url: str | None = None,
        public_profile_fields: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Build `data` for `UserProfileUpdated` v1."""
        return {
            "userId": _require_non_empty(str(user_id), "userId"),
            "displayName": _require_non_empty(display_name, "displayName"),
            "avatarMediaId": _optional_str(avatar_media_id),
            "coverMediaId": _optional_str(cover_media_id),
            "avatarUrl": avatar_url,
            "publicProfileFields": list(public_profile_fields),
        }

    @staticmethod
    def build_user_deactivated(*, user_id: int | str) -> dict[str, Any]:
        """Build `data` for `UserDeactivated` v1."""
        return {
            "userId": _require_non_empty(str(user_id), "userId"),
        }

    @classmethod
    def publish_user_registered(
        cls,
        session: Session,
        *,
        user_id: int | str,
        display_name: str,
    ) -> Event:
        """Write a `UserRegistered` v1 event into the service outbox."""
        return publish(
            session,
            "UserRegistered",
            cls.build_user_registered(user_id=user_id, display_name=display_name),
            producer=PRODUCER,
            version=EVENT_VERSION,
        )

    @classmethod
    def publish_user_profile_updated(
        cls,
        session: Session,
        *,
        user_id: int | str,
        display_name: str,
        avatar_media_id: str | UUID | None = None,
        cover_media_id: str | UUID | None = None,
        avatar_url: str | None = None,
        public_profile_fields: Sequence[str] = (),
    ) -> Event:
        """Write a `UserProfileUpdated` v1 event into the service outbox."""
        return publish(
            session,
            "UserProfileUpdated",
            cls.build_user_profile_updated(
                user_id=user_id,
                display_name=display_name,
                avatar_media_id=avatar_media_id,
                cover_media_id=cover_media_id,
                avatar_url=avatar_url,
                public_profile_fields=public_profile_fields,
            ),
            producer=PRODUCER,
            version=EVENT_VERSION,
        )

    @classmethod
    def publish_user_deactivated(
        cls,
        session: Session,
        *,
        user_id: int | str,
    ) -> Event:
        """Write a `UserDeactivated` v1 event into the service outbox."""
        return publish(
            session,
            "UserDeactivated",
            cls.build_user_deactivated(user_id=user_id),
            producer=PRODUCER,
            version=EVENT_VERSION,
        )
