"""Read model repository for Discovery (`search_documents`, `rm_*`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.orm import Session

EngagementType = Literal["LIKE", "SAVE"]

_UPSERT_DISH_SQL = sa.text(
    """
    INSERT INTO rm_dishes (id, name, name_normalized, updated_at)
    VALUES (
        :id,
        :name,
        lower(public.unaccent(btrim(regexp_replace(
            normalize(coalesce(:name, ''), NFC), '[[:space:]]+', ' ', 'g'
        )))),
        :updated_at
    )
    ON CONFLICT (id) DO UPDATE SET
        name = EXCLUDED.name,
        name_normalized = EXCLUDED.name_normalized,
        updated_at = EXCLUDED.updated_at
    WHERE EXCLUDED.updated_at >= rm_dishes.updated_at
    """
)

_UPSERT_RESTAURANT_SQL = sa.text(
    """
    INSERT INTO rm_restaurants (
        id, name, name_normalized, address, latitude, longitude, updated_at
    )
    VALUES (
        :id,
        :name,
        lower(public.unaccent(btrim(regexp_replace(
            normalize(coalesce(:name, ''), NFC), '[[:space:]]+', ' ', 'g'
        )))),
        :address, :latitude, :longitude, :updated_at
    )
    ON CONFLICT (id) DO UPDATE SET
        name = EXCLUDED.name,
        name_normalized = EXCLUDED.name_normalized,
        address = EXCLUDED.address,
        latitude = EXCLUDED.latitude,
        longitude = EXCLUDED.longitude,
        updated_at = EXCLUDED.updated_at
    WHERE EXCLUDED.updated_at >= rm_restaurants.updated_at
    """
)

_UPSERT_SEARCH_DOC_SQL = sa.text(
    """
    INSERT INTO search_documents (
        post_id, author_id, dish_id, dish_name, dish_name_normalized,
        caption, caption_normalized, tags, restaurant_id, restaurant_name,
        first_image_url, is_hidden, created_at, updated_at
    )
    VALUES (
        :post_id,
        :author_id,
        :dish_id,
        :dish_name,
        lower(public.unaccent(btrim(regexp_replace(
            normalize(coalesce(:dish_name, ''), NFC), '[[:space:]]+', ' ', 'g'
        )))),
        :caption,
        lower(public.unaccent(btrim(regexp_replace(
            normalize(coalesce(:caption, ''), NFC), '[[:space:]]+', ' ', 'g'
        )))),
        :tags, :restaurant_id, :restaurant_name,
        :first_image_url, :is_hidden, :created_at, :updated_at
    )
    ON CONFLICT (post_id) DO UPDATE SET
        author_id = EXCLUDED.author_id,
        dish_id = EXCLUDED.dish_id,
        dish_name = EXCLUDED.dish_name,
        dish_name_normalized = EXCLUDED.dish_name_normalized,
        caption = EXCLUDED.caption,
        caption_normalized = EXCLUDED.caption_normalized,
        tags = EXCLUDED.tags,
        restaurant_id = EXCLUDED.restaurant_id,
        restaurant_name = EXCLUDED.restaurant_name,
        first_image_url = EXCLUDED.first_image_url,
        is_hidden = EXCLUDED.is_hidden,
        updated_at = EXCLUDED.updated_at
    WHERE EXCLUDED.updated_at >= search_documents.updated_at
    """
).bindparams(sa.bindparam("tags", type_=pg.ARRAY(sa.Text())))

_DELETE_SEARCH_DOC_SQL = sa.text("DELETE FROM search_documents WHERE post_id = :post_id")
_DELETE_POST_ENGAGEMENT_SQL = sa.text("DELETE FROM rm_engagement_events WHERE post_id = :post_id")
_DELETE_POST_TRENDING_SQL = sa.text("DELETE FROM trending_post_snapshots WHERE post_id = :post_id")

_UPSERT_LIKE_SQL = sa.text(
    """
    INSERT INTO rm_engagement_events (post_id, actor_id, event_type, occurred_at)
    VALUES (:post_id, :actor_id, 'LIKE', :occurred_at)
    ON CONFLICT (post_id, actor_id, event_type) DO UPDATE SET
        occurred_at = EXCLUDED.occurred_at
    """
)

_INSERT_SAVE_SQL = sa.text(
    """
    INSERT INTO rm_engagement_events (post_id, actor_id, event_type, occurred_at)
    VALUES (:post_id, :actor_id, 'SAVE', :occurred_at)
    ON CONFLICT (post_id, actor_id, event_type) DO NOTHING
    """
)

_DELETE_ENGAGEMENT_SQL = sa.text(
    """
    DELETE FROM rm_engagement_events
    WHERE post_id = :post_id AND actor_id = :actor_id AND event_type = :event_type
    """
)


@dataclass(frozen=True, slots=True)
class SearchDocumentRecord:
    """Projected search document row stored in `search_documents`."""

    post_id: int
    author_id: int
    dish_id: int
    dish_name: str
    caption: str | None
    tags: tuple[str, ...]
    restaurant_id: int | None
    restaurant_name: str | None
    first_image_url: str | None
    is_hidden: bool
    created_at: datetime


class ReadModelRepository:
    """Read/write persistence for Discovery read model tables."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_dish(self, dish_id: int, name: str, *, updated_at: datetime) -> None:
        """Insert or update a projected dish in `rm_dishes`."""
        self._session.execute(
            _UPSERT_DISH_SQL,
            {"id": dish_id, "name": name, "updated_at": updated_at},
        )

    def upsert_restaurant(
        self,
        restaurant_id: int,
        name: str,
        address: str | None,
        latitude: float | None,
        longitude: float | None,
        *,
        updated_at: datetime,
    ) -> None:
        """Insert or update a projected restaurant in `rm_restaurants`."""
        self._session.execute(
            _UPSERT_RESTAURANT_SQL,
            {
                "id": restaurant_id,
                "name": name,
                "address": address,
                "latitude": latitude,
                "longitude": longitude,
                "updated_at": updated_at,
            },
        )

    def upsert_search_document(
        self,
        *,
        post_id: int,
        author_id: int,
        dish_id: int,
        dish_name: str,
        caption: str | None,
        tags: list[str],
        restaurant_id: int | None,
        restaurant_name: str | None,
        first_image_url: str | None,
        is_hidden: bool,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        """Insert or update a post document in `search_documents`."""
        self._session.execute(
            _UPSERT_SEARCH_DOC_SQL,
            {
                "post_id": post_id,
                "author_id": author_id,
                "dish_id": dish_id,
                "dish_name": dish_name,
                "caption": caption,
                "tags": list(tags),
                "restaurant_id": restaurant_id,
                "restaurant_name": restaurant_name,
                "first_image_url": first_image_url,
                "is_hidden": is_hidden,
                "created_at": created_at,
                "updated_at": updated_at,
            },
        )

    def delete_post(self, post_id: int) -> None:
        """Remove a deleted post from `search_documents`, engagement, and snapshots."""
        params = {"post_id": post_id}
        self._session.execute(_DELETE_SEARCH_DOC_SQL, params)
        self._session.execute(_DELETE_POST_ENGAGEMENT_SQL, params)
        self._session.execute(_DELETE_POST_TRENDING_SQL, params)

    def record_engagement(
        self,
        post_id: int,
        actor_id: int,
        event_type: EngagementType,
        occurred_at: datetime,
    ) -> None:
        """Record a LIKE or SAVE engagement event in `rm_engagement_events`."""
        stmt = _UPSERT_LIKE_SQL if event_type == "LIKE" else _INSERT_SAVE_SQL
        self._session.execute(
            stmt,
            {"post_id": post_id, "actor_id": actor_id, "occurred_at": occurred_at},
        )

    def remove_engagement(
        self,
        post_id: int,
        actor_id: int,
        event_type: EngagementType,
    ) -> None:
        """Remove a LIKE or SAVE engagement event from `rm_engagement_events`."""
        self._session.execute(
            _DELETE_ENGAGEMENT_SQL,
            {"post_id": post_id, "actor_id": actor_id, "event_type": event_type},
        )

    def get_search_document(self, post_id: int) -> SearchDocumentRecord | None:
        """Fetch a single `search_documents` row by `post_id`."""
        row = (
            self._session.execute(
                sa.text(
                    """
                    SELECT post_id, author_id, dish_id, dish_name, caption, tags,
                           restaurant_id, restaurant_name, first_image_url, is_hidden, created_at
                    FROM search_documents
                    WHERE post_id = :post_id
                    """
                ),
                {"post_id": post_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return SearchDocumentRecord(
            post_id=int(row["post_id"]),
            author_id=int(row["author_id"]),
            dish_id=int(row["dish_id"]),
            dish_name=str(row["dish_name"]),
            caption=str(row["caption"]) if row["caption"] is not None else None,
            tags=tuple(str(tag) for tag in (row["tags"] or ())),
            restaurant_id=int(row["restaurant_id"]) if row["restaurant_id"] is not None else None,
            restaurant_name=(
                str(row["restaurant_name"]) if row["restaurant_name"] is not None else None
            ),
            first_image_url=(
                str(row["first_image_url"]) if row["first_image_url"] is not None else None
            ),
            is_hidden=bool(row["is_hidden"]),
            created_at=row["created_at"],
        )

    def count_engagement(self, post_id: int, event_type: EngagementType) -> int:
        """Count rows in `rm_engagement_events` for a post and engagement type."""
        count = self._session.scalar(
            sa.text(
                "SELECT count(*) FROM rm_engagement_events "
                "WHERE post_id = :post_id AND event_type = :event_type"
            ),
            {"post_id": post_id, "event_type": event_type},
        )
        return int(count or 0)
