"""Bounded public projections: no account secrets, no lazy loading, no per-post queries."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import posts
from tomateto.services.content.contracts import (
    AuthorLookup,
    BlockLookup,
    ViewerStateLookup,
)
from tomateto.services.content.domain.paging import PostCursor


@dataclass(frozen=True)
class ImageView:
    id: int
    url: str
    position: int


@dataclass(frozen=True)
class PostView:
    id: int
    user_id: int
    dish_name: str
    caption: str | None
    address: str | None
    price_range: str | None
    feeling: str | None
    latitude: float | None
    longitude: float | None
    ingredients: list[str]
    instructions: list[str]
    created_at: datetime
    updated_at: datetime
    author_name: str | None
    avatar_url: str | None
    restaurant_id: int | None
    restaurant_name: str | None
    restaurant_address: str | None
    restaurant_latitude: float | None
    restaurant_longitude: float | None
    images: list[ImageView]
    like_count: int
    is_liked: bool | None
    is_saved: bool | None


SQL = """
WITH wanted AS (SELECT unnest(CAST(:ids AS bigint[])) AS id),
imgs AS (SELECT pi.post_id, jsonb_agg(jsonb_build_object('id',pi.id,'url',ma.url,
    'position',pi.position) ORDER BY pi.position,pi.id) AS items
    FROM post_images pi JOIN wanted w ON w.id=pi.post_id
    JOIN media_assets ma ON ma.id=pi.media_id GROUP BY pi.post_id)
SELECT p.*, d.name AS dish_name,
 r.name AS restaurant_name, r.address AS restaurant_address,
 r.latitude AS restaurant_latitude, r.longitude AS restaurant_longitude,
 coalesce(imgs.items,'[]'::jsonb) AS images
FROM posts p JOIN wanted w ON w.id=p.id JOIN dishes d ON d.id=p.dish_id
LEFT JOIN restaurants r ON r.id=p.restaurant_id
LEFT JOIN imgs ON imgs.post_id=p.id
WHERE (NOT p.is_hidden OR (CAST(:own_hidden AS boolean) AND p.user_id=:viewer))
AND NOT (p.user_id = ANY(CAST(:excluded_user_ids AS bigint[])))
"""

LATEST_IDS_SQL = """
SELECT p.id, p.created_at
FROM posts p
WHERE p.is_hidden = false
  AND (CAST(:author_id AS bigint) IS NULL OR p.user_id = CAST(:author_id AS bigint))
  AND NOT (p.user_id = ANY(CAST(:excluded_user_ids AS bigint[])))
  AND (
    CAST(:after_time AS timestamptz) IS NULL
    OR (p.created_at, p.id) < (CAST(:after_time AS timestamptz), CAST(:after_id AS bigint))
  )
ORDER BY p.created_at DESC, p.id DESC
LIMIT :limit
"""


class PostProjection:
    def __init__(
        self,
        session: Session,
        *,
        author_lookup: AuthorLookup | None = None,
        viewer_state_lookup: ViewerStateLookup | None = None,
        block_lookup: BlockLookup | None = None,
    ) -> None:
        self.session = session
        self._author_lookup = author_lookup
        self._viewer_state_lookup = viewer_state_lookup
        self._block_lookup = block_lookup

    def list_latest_ids(
        self,
        first: int,
        viewer_id: int | None,
        *,
        author_id: int | None = None,
        after_time: datetime | None = None,
        after_id: int | None = None,
        excluded_user_ids: Collection[int] | None = None,
    ) -> tuple[list[tuple[int, datetime]], bool]:
        """Return lightweight (post_id, created_at) keys and has_next_page via ix_posts_feed."""
        if excluded_user_ids is not None:
            excluded = list(excluded_user_ids)
        elif viewer_id is not None and self._block_lookup is not None:
            excluded = list(self._block_lookup.for_viewer(viewer_id))
        else:
            excluded = []

        rows = list(
            self.session.execute(
                text(LATEST_IDS_SQL),
                {
                    "author_id": author_id,
                    "excluded_user_ids": excluded,
                    "after_time": after_time,
                    "after_id": after_id,
                    "limit": first + 1,
                },
            ).mappings()
        )
        has_next_page = len(rows) > first
        items = [(int(row["id"]), row["created_at"]) for row in rows[:first]]
        return items, has_next_page

    def read(
        self,
        ids: list[int],
        viewer_id: int | None,
        *,
        own_hidden: bool = False,
        excluded_user_ids: Collection[int] | None = None,
    ) -> dict[int, PostView]:
        if not ids:
            return {}
        if excluded_user_ids is not None:
            excluded = list(excluded_user_ids)
        elif viewer_id is not None and not own_hidden and self._block_lookup is not None:
            excluded = list(self._block_lookup.for_viewer(viewer_id))
        else:
            excluded = []

        rows = list(
            self.session.execute(
                text(SQL),
                {
                    "ids": ids,
                    "viewer": viewer_id,
                    "own_hidden": own_hidden,
                    "excluded_user_ids": excluded,
                },
            ).mappings()
        )
        if not rows:
            return {}

        author_ids = list(dict.fromkeys(int(row["user_id"]) for row in rows))
        post_ids = [int(row["id"]) for row in rows]

        authors = (
            self._author_lookup.batch_get(author_ids, viewer_id=viewer_id)
            if self._author_lookup is not None
            else {}
        )
        viewer_states = (
            self._viewer_state_lookup.batch_get(post_ids, viewer_id=viewer_id)
            if self._viewer_state_lookup is not None
            else {}
        )

        result: dict[int, PostView] = {}
        for row in rows:
            post_id = int(row["id"])
            user_id = int(row["user_id"])
            author = authors.get(user_id)
            viewer_state = viewer_states.get(post_id)
            result[post_id] = PostView(
                id=post_id,
                user_id=user_id,
                dish_name=str(row["dish_name"]),
                caption=row["caption"],
                address=row["location_address"],
                price_range=row["price_range"],
                feeling=row["feeling"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                ingredients=list(row["recipe_ingredients"]),
                instructions=list(row["recipe_steps"]),
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                author_name=author.display_name if author is not None else None,
                avatar_url=author.avatar_url if author is not None else None,
                restaurant_id=row["restaurant_id"],
                restaurant_name=row["restaurant_name"],
                restaurant_address=row["restaurant_address"],
                restaurant_latitude=row["restaurant_latitude"],
                restaurant_longitude=row["restaurant_longitude"],
                images=[ImageView(**image) for image in row["images"]],
                like_count=viewer_state.like_count if viewer_state is not None else 0,
                is_liked=(
                    viewer_state.is_liked
                    if viewer_state is not None
                    else (None if viewer_id is None else False)
                ),
                is_saved=(
                    viewer_state.is_saved
                    if viewer_state is not None
                    else (None if viewer_id is None else False)
                ),
            )
        return result

    def allocate_id(self, table: str) -> int:
        if table not in {"posts", "post_images"}:
            raise ValueError("Unsupported identity")
        return int(
            self.session.execute(
                text("SELECT nextval(pg_get_serial_sequence(:table, 'id'))"), {"table": table}
            ).scalar_one()
        )

    def owned_ids(self, owner: int, first: int, after: PostCursor | None) -> list[PostCursor]:
        statement = select(posts.c.id, posts.c.created_at).where(posts.c.user_id == owner)
        if after:
            statement = statement.where(text("(created_at, id) < (:at, :id)"))
        rows = self.session.execute(
            statement.order_by(posts.c.created_at.desc(), posts.c.id.desc()).limit(first + 1),
            {"at": after.created_at, "id": after.id} if after else {},
        ).mappings()
        return [PostCursor(row["created_at"], int(row["id"])) for row in rows]
