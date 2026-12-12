"""Local read-model repository for `profile_media_grants`."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import profile_media_grants


class ProfileMediaGrantsRepository:
    """Manage public visibility grants for user avatar/cover media assets."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure_consumed_grant(
        self,
        *,
        media_id: UUID,
        user_id: int,
        purpose: str,
        updated_at: datetime,
    ) -> None:
        """Record an unpublicized grant when an AVATAR/COVER asset is consumed."""
        if purpose not in {"AVATAR", "COVER"}:
            return
        self.session.execute(
            pg_insert(profile_media_grants)
            .values(
                media_id=media_id,
                user_id=user_id,
                purpose=purpose,
                is_public=False,
                updated_at=updated_at,
            )
            .on_conflict_do_nothing(index_elements=[profile_media_grants.c.media_id])
        )

    def upsert_user_grants(
        self,
        *,
        user_id: int,
        avatar_media_id: UUID | None,
        cover_media_id: UUID | None,
        public_profile_fields: Collection[str],
        updated_at: datetime,
    ) -> None:
        """Sync avatar and cover public grants from a `UserProfileUpdated` event."""
        fields = set(public_profile_fields)
        for purpose, media_id, is_public in (
            ("AVATAR", avatar_media_id, "avatarUrl" in fields),
            ("COVER", cover_media_id, "coverUrl" in fields),
        ):
            revoke_stmt = update(profile_media_grants).where(
                profile_media_grants.c.user_id == user_id,
                profile_media_grants.c.purpose == purpose,
            )
            if media_id is not None:
                revoke_stmt = revoke_stmt.where(profile_media_grants.c.media_id != media_id)
            self.session.execute(revoke_stmt.values(is_public=False, updated_at=updated_at))

            if media_id is not None:
                self.session.execute(
                    pg_insert(profile_media_grants)
                    .values(
                        media_id=media_id,
                        user_id=user_id,
                        purpose=purpose,
                        is_public=is_public,
                        updated_at=updated_at,
                    )
                    .on_conflict_do_update(
                        index_elements=[profile_media_grants.c.media_id],
                        set_={
                            "user_id": user_id,
                            "purpose": purpose,
                            "is_public": is_public,
                            "updated_at": updated_at,
                        },
                    )
                )
