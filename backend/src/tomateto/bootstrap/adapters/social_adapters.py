"""In-process batch adapters implementing Social's lookup Protocols."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.services.social.contracts import PostCard, UserProfile, VisiblePost


class SqlPostVisibility:
    """Checks post visibility in Content's `posts` table."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def find_visible(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> VisiblePost | None:
        row = (
            self._session.execute(
                text("SELECT id, user_id, is_hidden FROM posts WHERE id = :post_id"),
                {"post_id": post_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        author_id = int(row["user_id"])
        if author_id in excluded_user_ids:
            return None
        if bool(row["is_hidden"]) and viewer_id != author_id:
            return None
        return VisiblePost(post_id=int(row["id"]), author_id=author_id)


class SqlUserProfileLookup:
    """Batch reader for Identity user profiles."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_profiles(self, user_ids: Sequence[int]) -> dict[int, UserProfile]:
        ids = list(dict.fromkeys(user_ids))
        if not ids:
            return {}
        rows = self._session.execute(
            text(
                "SELECT id, username, display_name, bio, avatar_media_id, "
                "public_profile_fields, is_active "
                "FROM users WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        ).mappings()
        result: dict[int, UserProfile] = {}
        for row in rows:
            uid = int(row["id"])
            avatar_media_id = row["avatar_media_id"]
            result[uid] = UserProfile(
                id=uid,
                username=row["username"],
                display_name=str(row["display_name"]),
                bio=row["bio"],
                avatar_url=f"/media/{avatar_media_id}" if avatar_media_id is not None else None,
                public_profile_fields=tuple(row["public_profile_fields"] or ()),
                is_active=bool(row["is_active"]),
            )
        return result


class SqlPostCardsLookup:
    """Batch reader for viewable post cards from Content's `posts` & `post_images`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def read_cards(
        self,
        post_ids: Sequence[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, PostCard]:
        ids = list(dict.fromkeys(post_ids))
        if not ids:
            return {}
        rows = self._session.execute(
            text(
                "SELECT p.id AS post_id, p.user_id AS author_id, "
                "u.display_name AS author_display_name, u.public_profile_fields AS fields, "
                "p.caption, p.is_hidden, p.created_at, img.media_id AS first_media_id "
                "FROM posts p "
                "LEFT JOIN users u ON u.id = p.user_id "
                "LEFT JOIN LATERAL ("
                "  SELECT pi.media_id FROM post_images pi "
                "  WHERE pi.post_id = p.id ORDER BY pi.position ASC LIMIT 1"
                ") img ON true "
                "WHERE p.id = ANY(:ids)"
            ),
            {"ids": ids},
        ).mappings()
        result: dict[int, PostCard] = {}
        excluded = set(excluded_user_ids)
        for row in rows:
            author_id = int(row["author_id"])
            if author_id in excluded:
                continue
            if bool(row["is_hidden"]) and viewer_id != author_id:
                continue
            fields = set(row["fields"] or ())
            is_owner = viewer_id is not None and viewer_id == author_id
            raw_name = row["author_display_name"]
            author_display_name = (
                str(raw_name)
                if raw_name is not None and (is_owner or "displayName" in fields)
                else None
            )
            first_media_id = row["first_media_id"]
            post_id = int(row["post_id"])
            result[post_id] = PostCard(
                post_id=post_id,
                author_id=author_id,
                author_display_name=author_display_name,
                caption=row["caption"],
                first_image_url=f"/media/{first_media_id}" if first_media_id is not None else None,
                created_at=row["created_at"],
            )
        return result
