"""Outbox event builders and publishers for the Content service."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import (
    dishes,
    media_assets,
    post_images,
    post_tags,
    restaurants,
    tags,
)
from tomateto.service_kit.events import Event, publish
from tomateto.services.content.domain.records import PostRecord

PRODUCER: Final[str] = "content"
EVENT_VERSION: Final[int] = 1


def _format_utc(instant: datetime) -> str:
    aware = instant.replace(tzinfo=UTC) if instant.tzinfo is None else instant.astimezone(UTC)
    return aware.isoformat().replace("+00:00", "Z")


def has_outbox_table(session: Session) -> bool:
    """Return True when the `outbox` table exists in the current database schema."""
    return bool(session.execute(text("SELECT to_regclass('outbox') IS NOT NULL")).scalar_one())


class ContentEvents:
    """Contract v1 event payload builders and outbox publishers for Content."""

    @staticmethod
    def build_post_state_data(
        *,
        post: PostRecord,
        dish_name: str,
        tags_list: Sequence[str] = (),
        restaurant: dict[str, Any] | None = None,
        first_image_url: str | None = None,
    ) -> dict[str, Any]:
        """Build `data` for `PostCreated` and `PostUpdated` v1 (Issue #72 Option B)."""
        return {
            "postId": str(post.id),
            "authorId": str(post.user_id),
            "dishId": str(post.dish_id),
            "dishName": dish_name,
            "caption": post.caption,
            "tags": list(tags_list),
            "restaurant": restaurant,
            "firstImageUrl": first_image_url,
            "isHidden": bool(post.is_hidden),
            "createdAt": _format_utc(post.created_at),
        }

    @staticmethod
    def build_post_deleted_data(*, post_id: int | str) -> dict[str, Any]:
        """Build `data` for `PostDeleted` v1."""
        return {"postId": str(post_id)}

    @classmethod
    def _load_post_payload(cls, session: Session, post: PostRecord) -> dict[str, Any]:
        dish_name = str(
            session.execute(select(dishes.c.name).where(dishes.c.id == post.dish_id)).scalar_one()
        )
        tag_rows = session.execute(
            select(tags.c.name)
            .select_from(post_tags.join(tags, tags.c.id == post_tags.c.tag_id))
            .where(post_tags.c.post_id == post.id)
            .order_by(tags.c.id)
        ).scalars()
        tags_list = [str(name) for name in tag_rows]

        restaurant_data: dict[str, Any] | None = None
        if post.restaurant_id is not None:
            r_row = (
                session.execute(
                    select(
                        restaurants.c.id,
                        restaurants.c.name,
                        restaurants.c.address,
                        restaurants.c.latitude,
                        restaurants.c.longitude,
                    ).where(restaurants.c.id == post.restaurant_id)
                )
                .mappings()
                .first()
            )
            if r_row is not None:
                restaurant_data = {
                    "id": str(r_row["id"]),
                    "name": str(r_row["name"]),
                    "address": r_row["address"],
                    "latitude": r_row["latitude"],
                    "longitude": r_row["longitude"],
                }

        first_image_url = session.execute(
            select(media_assets.c.url)
            .select_from(
                post_images.join(media_assets, media_assets.c.id == post_images.c.media_id)
            )
            .where(post_images.c.post_id == post.id)
            .order_by(post_images.c.position.asc(), post_images.c.id.asc())
            .limit(1)
        ).scalar_one_or_none()

        return cls.build_post_state_data(
            post=post,
            dish_name=dish_name,
            tags_list=tags_list,
            restaurant=restaurant_data,
            first_image_url=str(first_image_url) if first_image_url is not None else None,
        )

    @classmethod
    def publish_post_created(cls, session: Session, post: PostRecord) -> Event | None:
        """Write a `PostCreated` v1 event into `outbox` in the current transaction."""
        if not has_outbox_table(session):
            return None
        data = cls._load_post_payload(session, post)
        return publish(session, "PostCreated", data, producer=PRODUCER, version=EVENT_VERSION)

    @classmethod
    def publish_post_updated(cls, session: Session, post: PostRecord) -> Event | None:
        """Write a `PostUpdated` v1 event into `outbox` in the current transaction."""
        if not has_outbox_table(session):
            return None
        data = cls._load_post_payload(session, post)
        return publish(session, "PostUpdated", data, producer=PRODUCER, version=EVENT_VERSION)

    @classmethod
    def publish_post_deleted(cls, session: Session, post_id: int | UUID) -> Event | None:
        """Write a `PostDeleted` v1 event into `outbox` in the current transaction."""
        if not has_outbox_table(session):
            return None
        return publish(
            session,
            "PostDeleted",
            cls.build_post_deleted_data(post_id=str(post_id)),
            producer=PRODUCER,
            version=EVENT_VERSION,
        )
