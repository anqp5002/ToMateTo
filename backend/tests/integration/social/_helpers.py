"""Local test helpers for `tests/integration/social/` on `db.testing`."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event
from tomateto.service_kit.testing import InMemoryBus
from tomateto.services.social.contracts import (
    PostCard,
    UserProfile,
    VisiblePost,
)
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository


def sync_sequences(session: Session) -> None:
    """Advance PostgreSQL identity sequences past pre-seeded `db.testing` IDs."""
    for table in ("users", "dishes", "posts", "collections", "notifications"):
        session.execute(
            text(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'),"  # noqa: S608
                f" COALESCE((SELECT MAX(id) FROM {table}), 1), true)"
            )
        )


def seed_author_post(
    session: Session,
    *,
    post_id: int,
    author_id: int,
    dish_id: int = 1,
    dish_name: str = "Món kiểm thử",
    caption: str | None = None,
    first_image_url: str | None = None,
    is_hidden: bool = False,
    created_at: datetime | None = None,
) -> None:
    """Insert/update an `author_posts` row for Social read-model tests."""
    AuthorPostRepository(session).upsert(
        post_id=post_id,
        author_id=author_id,
        dish_id=dish_id,
        dish_name=dish_name,
        caption=caption,
        first_image_url=first_image_url,
        is_hidden=is_hidden,
        created_at=created_at or datetime.now(tz=UTC),
    )


def deliver_outbox(session: Session, bus: InMemoryBus) -> list[Event]:
    """Read unpublished outbox rows, deliver via `InMemoryBus`, and mark `published_at`."""
    rows = (
        session.execute(
            text(
                "SELECT id, type, version, occurred_at, producer, data "
                "FROM outbox WHERE published_at IS NULL ORDER BY occurred_at, id"
            )
        )
        .mappings()
        .all()
    )
    delivered: list[Event] = []
    for row in rows:
        event = Event(
            id=row["id"],
            type=str(row["type"]),
            version=int(row["version"]),
            occurred_at=row["occurred_at"],
            producer=str(row["producer"]),
            data=dict(row["data"]),
        )
        bus.deliver(session, event)
        session.execute(
            text("UPDATE outbox SET published_at = now() WHERE id = :id"),
            {"id": event.id},
        )
        delivered.append(event)
    return delivered


class DbUserProfileLookup:
    """Test adapter implementing `UserProfileLookup` against test `users` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_profiles(self, user_ids: Sequence[int]) -> dict[int, UserProfile]:
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return {}
        rows = (
            self._session.execute(
                text(
                    "SELECT u.id, u.username, u.display_name, u.bio, "
                    "ma.url AS avatar_url, u.public_profile_fields, u.is_active "
                    "FROM users u "
                    "LEFT JOIN media_assets ma ON ma.id = u.avatar_media_id "
                    "WHERE u.id = ANY(:ids)"
                ),
                {"ids": unique_ids},
            )
            .mappings()
            .all()
        )
        return {
            int(row["id"]): UserProfile(
                id=int(row["id"]),
                username=row["username"],
                display_name=str(row["display_name"]),
                bio=row["bio"],
                avatar_url=row["avatar_url"],
                public_profile_fields=tuple(row["public_profile_fields"] or ()),
                is_active=bool(row["is_active"]),
            )
            for row in rows
        }


class DbPostVisibility:
    """Test adapter implementing `PostVisibility` against test `posts` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def find_visible(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None:
        _ = viewer_id
        row = (
            self._session.execute(
                text("SELECT id, user_id, is_hidden FROM posts WHERE id = :pid"),
                {"pid": post_id},
            )
            .mappings()
            .first()
        )
        if row is None or bool(row["is_hidden"]):
            return None
        author_id = int(row["user_id"])
        if author_id in excluded_user_ids:
            return None
        return VisiblePost(post_id=int(row["id"]), author_id=author_id)


class DbPostCardsLookup:
    """Test adapter implementing `PostCardsLookup` against test `posts`/`users` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def read_cards(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostCard]:
        unique_ids = list(dict.fromkeys(post_ids))
        if not unique_ids:
            return {}
        rows = (
            self._session.execute(
                text(
                    "SELECT p.id, p.user_id, p.caption, p.created_at, p.is_hidden, "
                    "CASE WHEN u.id = :viewer OR 'displayName' = ANY(u.public_profile_fields) "
                    "THEN u.display_name END AS author_display_name, "
                    "(SELECT ma.url FROM post_images pi "
                    "JOIN media_assets ma ON ma.id = pi.media_id "
                    "WHERE pi.post_id = p.id ORDER BY pi.position ASC, pi.id ASC LIMIT 1) "
                    "AS first_image_url "
                    "FROM posts p JOIN users u ON u.id = p.user_id "
                    "WHERE p.id = ANY(:ids) AND p.is_hidden = false"
                ),
                {"ids": unique_ids, "viewer": viewer_id},
            )
            .mappings()
            .all()
        )
        excluded = set(excluded_user_ids)
        by_id = {
            int(row["id"]): PostCard(
                post_id=int(row["id"]),
                author_id=int(row["user_id"]),
                author_display_name=row["author_display_name"],
                caption=row["caption"],
                first_image_url=row["first_image_url"],
                created_at=row["created_at"],
            )
            for row in rows
            if int(row["user_id"]) not in excluded
        }
        return {pid: by_id[pid] for pid in unique_ids if pid in by_id}
