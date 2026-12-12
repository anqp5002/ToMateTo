"""In-process batch adapters implementing Content's lookup Protocols."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.content.contracts import (
    AuthorSummary,
    TrendingItem,
    TrendingPage,
    ViewerPostState,
)
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.dataaccess.ranked_cursor import RankedCursorCodec


class SqlAuthorLookup:
    """Batch reader for post authors respecting `public_profile_fields`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def batch_get(
        self, author_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, AuthorSummary]:
        ids = list(dict.fromkeys(author_ids))
        if not ids:
            return {}
        rows = self._session.execute(
            text(
                "SELECT id, display_name, avatar_media_id, public_profile_fields "
                "FROM users WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        ).mappings()
        result: dict[int, AuthorSummary] = {}
        for row in rows:
            user_id = int(row["id"])
            fields = set(row["public_profile_fields"] or ())
            is_owner = viewer_id is not None and viewer_id == user_id
            display_name = str(row["display_name"]) if is_owner or "displayName" in fields else None
            avatar_media_id = row["avatar_media_id"]
            avatar_url = (
                f"/media/{avatar_media_id}"
                if avatar_media_id is not None and (is_owner or "avatarUrl" in fields)
                else None
            )
            result[user_id] = AuthorSummary(
                user_id=user_id,
                display_name=display_name,
                avatar_url=avatar_url,
            )
        return result


class SqlViewerStateLookup:
    """Batch reader for like counts and viewer-scoped like/save state."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def batch_get(
        self, post_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, ViewerPostState]:
        ids = list(dict.fromkeys(post_ids))
        if not ids:
            return {}

        like_counts: dict[int, int] = {
            int(row["post_id"]): int(row["cnt"])
            for row in self._session.execute(
                text(
                    "SELECT post_id, COUNT(*)::int AS cnt "
                    "FROM likes WHERE post_id = ANY(:ids) GROUP BY post_id"
                ),
                {"ids": ids},
            ).mappings()
        }

        liked_ids: set[int] = set()
        saved_ids: set[int] = set()
        if viewer_id is not None:
            liked_ids = {
                int(row["post_id"])
                for row in self._session.execute(
                    text(
                        "SELECT post_id FROM likes "
                        "WHERE user_id = :viewer AND post_id = ANY(:ids)"
                    ),
                    {"viewer": viewer_id, "ids": ids},
                ).mappings()
            }
            saved_ids = {
                int(row["post_id"])
                for row in self._session.execute(
                    text(
                        "SELECT DISTINCT ci.post_id FROM collection_items ci "
                        "JOIN collections c ON c.id = ci.collection_id "
                        "WHERE c.user_id = :viewer AND ci.post_id = ANY(:ids)"
                    ),
                    {"viewer": viewer_id, "ids": ids},
                ).mappings()
            }

        return {
            post_id: ViewerPostState(
                post_id=post_id,
                like_count=like_counts.get(post_id, 0),
                is_liked=(post_id in liked_ids) if viewer_id is not None else None,
                is_saved=(post_id in saved_ids) if viewer_id is not None else None,
            )
            for post_id in ids
        }


class ServiceTrendingLookup:
    """In-process adapter from Discovery's `TrendingService` to Content's `TrendingLookup`."""

    def __init__(self, trending_service: TrendingService) -> None:
        self._trending_service = trending_service
        self._codec = RankedCursorCodec()

    def fetch_posts(
        self,
        *,
        run_id: int | None,
        after_score: Decimal | None,
        after_post_id: int | None,
        first: int,
        excluded_user_ids: Collection[int] = (),
    ) -> TrendingPage:
        cursor: str | None = None
        if run_id is not None and after_score is not None and after_post_id is not None:
            cursor = self._codec.encode_trending(
                run_id,
                after_score,
                after_post_id,
                scope="trending-posts:None",
            )
        result = self._trending_service.list_trending_posts(
            run_id,
            PageRequest(first=first, after=cursor),
            None,
            excluded_user_ids=frozenset(excluded_user_ids),
        )
        return TrendingPage(
            run_id=result.run_id,
            items=[
                TrendingItem(post_id=edge.node.post_id, score=edge.node.score)
                for edge in result.page.edges
            ],
            has_next_page=result.page.has_next,
        )
