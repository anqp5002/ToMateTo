"""Bounded public projections: no account secrets, no lazy loading, no per-post queries."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import RowMapping, select, text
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


_READ_BASE_SQL = """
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
WHERE {where_clause}
"""

_LATEST_IDS_TEMPLATE = """
SELECT p.id, p.created_at
FROM posts p
WHERE {where_clause}
ORDER BY p.created_at DESC, p.id DESC
LIMIT :limit
"""

_LATEST_PAGE_TEMPLATE = """
WITH page AS MATERIALIZED (
    SELECT p.*
    FROM posts p
    WHERE {where_clause}
    ORDER BY p.created_at DESC, p.id DESC
    LIMIT :limit
),
imgs AS (
    SELECT pi.post_id,
           jsonb_agg(
               jsonb_build_object('id', pi.id, 'url', ma.url, 'position', pi.position)
               ORDER BY pi.position, pi.id
           ) AS items
    FROM post_images pi
    JOIN page p ON p.id = pi.post_id
    JOIN media_assets ma ON ma.id = pi.media_id
    GROUP BY pi.post_id
)
SELECT p.*, d.name AS dish_name,
       r.name AS restaurant_name, r.address AS restaurant_address,
       r.latitude AS restaurant_latitude, r.longitude AS restaurant_longitude,
       coalesce(imgs.items, '[]'::jsonb) AS images
FROM page p
JOIN dishes d ON d.id = p.dish_id
LEFT JOIN restaurants r ON r.id = p.restaurant_id
LEFT JOIN imgs ON imgs.post_id = p.id
ORDER BY p.created_at DESC, p.id DESC
"""


def _build_latest_where(
    *,
    author_id: int | None,
    excluded: list[int],
    after_time: datetime | None,
    after_id: int | None,
) -> tuple[str, dict[str, Any]]:
    """Build keyset-friendly static WHERE clauses without `IS NULL OR` predicates.

    Omitting unused optional predicates allows PostgreSQL to cache a generic
    `Index Only Scan` / `Index Scan` plan on `ix_posts_feed` with an explicit
    `Index Cond` on `(created_at, id)` instead of re-planning every call.
    """
    clauses = ["p.is_hidden = false"]
    params: dict[str, Any] = {}
    if author_id is not None:
        clauses.append("p.user_id = CAST(:author_id AS bigint)")
        params["author_id"] = author_id
    if excluded:
        clauses.append("NOT (p.user_id = ANY(CAST(:excluded_user_ids AS bigint[])))")
        params["excluded_user_ids"] = excluded
    if after_time is not None and after_id is not None:
        clauses.append(
            "(p.created_at, p.id) < (CAST(:after_time AS timestamptz), CAST(:after_id AS bigint))"
        )
        params["after_time"] = after_time
        params["after_id"] = after_id
    return "\n  AND ".join(clauses), params


def _build_read_where(
    *,
    own_hidden: bool,
    viewer_id: int | None,
    excluded: list[int],
) -> tuple[str, dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if own_hidden and viewer_id is not None:
        clauses.append("(NOT p.is_hidden OR p.user_id = CAST(:viewer AS bigint))")
        params["viewer"] = viewer_id
    else:
        clauses.append("NOT p.is_hidden")
    if excluded:
        clauses.append("NOT (p.user_id = ANY(CAST(:excluded_user_ids AS bigint[])))")
        params["excluded_user_ids"] = excluded
    return "\n  AND ".join(clauses), params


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

    def _resolve_excluded(
        self,
        viewer_id: int | None,
        excluded_user_ids: Collection[int] | None,
        *,
        own_hidden: bool = False,
    ) -> list[int]:
        if excluded_user_ids is not None:
            return list(excluded_user_ids)
        if viewer_id is not None and not own_hidden and self._block_lookup is not None:
            return list(self._block_lookup.for_viewer(viewer_id))
        return []

    def _hydrate_rows(
        self,
        rows: Sequence[RowMapping],
        viewer_id: int | None,
    ) -> list[PostView]:
        if not rows:
            return []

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

        views: list[PostView] = []
        for row in rows:
            post_id = int(row["id"])
            user_id = int(row["user_id"])
            author = authors.get(user_id)
            viewer_state = viewer_states.get(post_id)
            views.append(
                PostView(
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
            )
        return views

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
        excluded = self._resolve_excluded(viewer_id, excluded_user_ids)
        if author_id is not None and author_id in excluded:
            return [], False
        where_clause, params = _build_latest_where(
            author_id=author_id,
            excluded=excluded,
            after_time=after_time,
            after_id=after_id,
        )
        params["limit"] = first + 1
        rows = list(
            self.session.execute(
                text(_LATEST_IDS_TEMPLATE.format(where_clause=where_clause)),
                params,
            ).mappings()
        )
        has_next_page = len(rows) > first
        items = [(int(row["id"]), row["created_at"]) for row in rows[:first]]
        return items, has_next_page

    def read_latest_page(
        self,
        first: int,
        viewer_id: int | None,
        *,
        author_id: int | None = None,
        after_time: datetime | None = None,
        after_id: int | None = None,
        excluded_user_ids: Collection[int] | None = None,
    ) -> tuple[list[PostView], bool]:
        """Fetch and hydrate a keyset-paginated LATEST page in a single Content SQL round-trip."""
        excluded = self._resolve_excluded(viewer_id, excluded_user_ids)
        if author_id is not None and author_id in excluded:
            return [], False
        where_clause, params = _build_latest_where(
            author_id=author_id,
            excluded=excluded,
            after_time=after_time,
            after_id=after_id,
        )
        params["limit"] = first + 1
        rows = list(
            self.session.execute(
                text(_LATEST_PAGE_TEMPLATE.format(where_clause=where_clause)),
                params,
            ).mappings()
        )
        has_next_page = len(rows) > first
        return self._hydrate_rows(rows[:first], viewer_id), has_next_page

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
        excluded = self._resolve_excluded(viewer_id, excluded_user_ids, own_hidden=own_hidden)
        where_clause, params = _build_read_where(
            own_hidden=own_hidden,
            viewer_id=viewer_id,
            excluded=excluded,
        )
        params["ids"] = ids

        rows = list(
            self.session.execute(
                text(_READ_BASE_SQL.format(where_clause=where_clause)),
                params,
            ).mappings()
        )
        return {view.id: view for view in self._hydrate_rows(rows, viewer_id)}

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
