"""Outbox event builders and publishers for the Social service."""

from __future__ import annotations

from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, publish

SOCIAL_PRODUCER: Final[str] = "social"


def _has_outbox_table(session: Session) -> bool:
    return session.execute(text("SELECT to_regclass('outbox')")).scalar_one() is not None


class SocialEvents:
    """Publish Social domain integration events into the transactional outbox."""

    @staticmethod
    def build_post_liked(
        *,
        post_id: int,
        liker_id: int,
        author_id: int,
        liked: bool,
    ) -> dict[str, object]:
        """Build `PostLiked` v1 event data payload."""
        return {
            "postId": str(post_id),
            "likerId": str(liker_id),
            "authorId": str(author_id),
            "liked": liked,
        }

    @staticmethod
    def build_post_saved(
        *,
        post_id: int,
        saver_id: int,
        author_id: int,
        saved: bool,
    ) -> dict[str, object]:
        """Build `PostSaved` v1 event data payload."""
        return {
            "postId": str(post_id),
            "saverId": str(saver_id),
            "authorId": str(author_id),
            "saved": saved,
        }

    @staticmethod
    def build_user_followed(
        *,
        follower_id: int,
        followee_id: int,
        followed: bool,
    ) -> dict[str, object]:
        """Build `UserFollowed` v1 event data payload."""
        return {
            "followerId": str(follower_id),
            "followeeId": str(followee_id),
            "followed": followed,
        }

    @staticmethod
    def build_user_blocked(
        *,
        blocker_id: int,
        blocked_id: int,
        blocked: bool,
    ) -> dict[str, object]:
        """Build `UserBlocked` v1 event data payload."""
        return {
            "blockerId": str(blocker_id),
            "blockedId": str(blocked_id),
            "blocked": blocked,
        }

    @classmethod
    def publish_post_liked(
        cls,
        session: Session,
        *,
        post_id: int,
        liker_id: int,
        author_id: int,
        liked: bool,
        require_outbox: bool = False,
    ) -> Event | None:
        """Write `PostLiked` to `outbox` in the caller's transaction."""
        if not require_outbox and not _has_outbox_table(session):
            return None
        return publish(
            session,
            "PostLiked",
            cls.build_post_liked(
                post_id=post_id,
                liker_id=liker_id,
                author_id=author_id,
                liked=liked,
            ),
            producer=SOCIAL_PRODUCER,
        )

    @classmethod
    def publish_post_saved(
        cls,
        session: Session,
        *,
        post_id: int,
        saver_id: int,
        author_id: int,
        saved: bool,
        require_outbox: bool = False,
    ) -> Event | None:
        """Write `PostSaved` to `outbox` in the caller's transaction."""
        if not require_outbox and not _has_outbox_table(session):
            return None
        return publish(
            session,
            "PostSaved",
            cls.build_post_saved(
                post_id=post_id,
                saver_id=saver_id,
                author_id=author_id,
                saved=saved,
            ),
            producer=SOCIAL_PRODUCER,
        )

    @classmethod
    def publish_user_followed(
        cls,
        session: Session,
        *,
        follower_id: int,
        followee_id: int,
        followed: bool,
    ) -> Event:
        """Write `UserFollowed` to `outbox` in the caller's transaction."""
        return publish(
            session,
            "UserFollowed",
            cls.build_user_followed(
                follower_id=follower_id,
                followee_id=followee_id,
                followed=followed,
            ),
            producer=SOCIAL_PRODUCER,
        )

    @classmethod
    def publish_user_blocked(
        cls,
        session: Session,
        *,
        blocker_id: int,
        blocked_id: int,
        blocked: bool,
    ) -> Event:
        """Write `UserBlocked` to `outbox` in the caller's transaction."""
        return publish(
            session,
            "UserBlocked",
            cls.build_user_blocked(
                blocker_id=blocker_id,
                blocked_id=blocked_id,
                blocked=blocked,
            ),
            producer=SOCIAL_PRODUCER,
        )
