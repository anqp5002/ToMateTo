"""Caller-transaction snapshot publication and viewer-filtered dish reads."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tomateto.service_kit.errors import ValidationError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.dataaccess.page import RepositoryPage
from tomateto.services.discovery.dataaccess.ranked_cursor import RankedCursorCodec, TrendingCursor
from tomateto.services.discovery.domain.trending import (
    TrendingDishSnapshot,
    TrendingPostSnapshot,
    TrendingRun,
    TrendingTagSnapshot,
)

SCORE_SQL = """
WITH bounds AS (
    SELECT CAST(:end_at AS timestamptz) - interval '7 days' AS lo,
           CAST(:end_at AS timestamptz) AS hi
), eligible AS MATERIALIZED (
    SELECT sd.post_id AS id, sd.dish_id, sd.created_at
    FROM search_documents sd CROSS JOIN bounds w
    WHERE NOT sd.is_hidden AND sd.created_at < w.hi
), likes_count AS (
    SELECT ev.post_id, count(*)::numeric AS n
    FROM rm_engagement_events ev JOIN eligible e ON e.id = ev.post_id CROSS JOIN bounds w
    WHERE ev.event_type = 'LIKE' AND ev.occurred_at >= w.lo AND ev.occurred_at < w.hi
    GROUP BY ev.post_id
), save_count AS (
    SELECT ev.post_id, count(*)::numeric AS n
    FROM rm_engagement_events ev JOIN eligible e ON e.id = ev.post_id CROSS JOIN bounds w
    WHERE ev.event_type = 'SAVE' AND ev.occurred_at >= w.lo AND ev.occurred_at < w.hi
    GROUP BY ev.post_id
), scored AS (
    SELECT e.id AS post_id, e.dish_id,
           CASE WHEN e.created_at >= w.lo THEN 1 ELSE 0 END AS new_post,
           coalesce(l.n, 0) + coalesce(s.n, 0) AS post_score,
           CASE WHEN e.created_at >= w.lo THEN 1 ELSE 0 END
               + coalesce(l.n, 0) + coalesce(s.n, 0) AS dish_score
    FROM eligible e CROSS JOIN bounds w
    LEFT JOIN likes_count l ON l.post_id = e.id
    LEFT JOIN save_count s ON s.post_id = e.id
)
SELECT s.post_id, s.dish_id, s.new_post, s.post_score, s.dish_score,
       ARRAY[]::bigint[] AS tag_ids
FROM scored s
WHERE s.dish_score > 0
ORDER BY s.post_id
"""


@dataclass(frozen=True)
class ScoredPost:
    post_id: int
    dish_id: int
    post_score: Decimal
    dish_score: Decimal
    tag_ids: tuple[int, ...]


@dataclass(frozen=True)
class SnapshotScore:
    target_id: int
    score: Decimal


@dataclass(frozen=True)
class CatalogDish:
    dish_id: int
    name: str


@dataclass(frozen=True)
class TrendingDish:
    dish_id: int
    name: str
    score: Decimal


@dataclass(frozen=True)
class TrendingPostItem:
    post_id: int
    score: Decimal


class TrendingSnapshotRepository:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._codec = RankedCursorCodec()

    def compute_scores(self, end_at: datetime) -> list[ScoredPost]:
        """Read all inputs in one database snapshot for the seven-day scores."""
        rows = self._session.execute(text(SCORE_SQL), {"end_at": end_at}).mappings()
        return [
            ScoredPost(
                int(row["post_id"]),
                int(row["dish_id"]),
                Decimal(row["post_score"]),
                Decimal(row["dish_score"]),
                tuple(row["tag_ids"]),
            )
            for row in rows
        ]

    def try_lock_for_publish(self) -> bool:
        return bool(self._session.scalar(text("SELECT pg_try_advisory_xact_lock(7101, 1)")))

    def latest_window_end(self) -> datetime | None:
        return self._session.scalar(
            select(TrendingRun.window_end)
            .order_by(TrendingRun.window_end.desc(), TrendingRun.id.desc())
            .limit(1)
        )

    def lock_publication_targets(self, scores: list[ScoredPost], tags: list[int]) -> bool:
        """Lock staged read-model parents in stable order and confirm none changed."""
        del tags
        posts = [item.post_id for item in scores]
        dishes = sorted({item.dish_id for item in scores})
        locked = self._session.execute(
            text(
                "SELECT post_id, dish_id, is_hidden FROM search_documents "
                "WHERE post_id = ANY(:ids) ORDER BY post_id FOR SHARE"
            ),
            {"ids": posts},
        ).all()
        if [(r.post_id, r.dish_id, r.is_hidden) for r in locked] != [
            (item.post_id, item.dish_id, False) for item in scores
        ]:
            return False
        if dishes:
            found = self._session.scalars(
                text("SELECT id FROM rm_dishes WHERE id = ANY(:ids) ORDER BY id FOR KEY SHARE"),
                {"ids": dishes},
            ).all()
            if list(found) != dishes:
                return False
        return True

    def latest_run(self) -> TrendingRun | None:
        return self._session.scalar(
            select(TrendingRun)
            .order_by(
                TrendingRun.published_at.desc(),
                TrendingRun.id.desc(),
            )
            .limit(1)
        )

    def find_run(self, run_id: int) -> TrendingRun | None:
        return self._session.get(TrendingRun, run_id)

    def publish(
        self,
        run: TrendingRun,
        posts: list[SnapshotScore],
        dishes: list[SnapshotScore],
        tags: list[SnapshotScore],
    ) -> TrendingRun:
        """Flush all groups together; the owning service commits or rolls back."""
        self._session.add(run)
        self._session.flush()
        self._session.add_all(
            [TrendingPostSnapshot(run_id=run.id, post_id=s.target_id, score=s.score) for s in posts]
        )
        self._session.add_all(
            [
                TrendingDishSnapshot(run_id=run.id, dish_id=s.target_id, score=s.score)
                for s in dishes
            ]
        )
        self._session.add_all(
            [TrendingTagSnapshot(run_id=run.id, tag_id=s.target_id, score=s.score) for s in tags]
        )
        self._session.flush()
        return run

    def list_seed_dishes(
        self, limit: int, *, run_id: int | None, excluded_user_ids: frozenset[int]
    ) -> list[CatalogDish]:
        # Exclude overlap before LIMIT, even for
        # a trending dish ranked below the current page of visible results.
        rows = self._session.execute(
            text("""
                SELECT d.id, d.name FROM rm_dishes d
                WHERE d.is_seed AND NOT EXISTS (
                    SELECT 1 FROM trending_dish_snapshots s
                    JOIN trending_post_snapshots ps ON ps.run_id = s.run_id
                    JOIN search_documents sd ON sd.post_id = ps.post_id
                    WHERE s.run_id = :run_id AND s.dish_id = d.id AND sd.dish_id = d.id
                      AND NOT sd.is_hidden
                      AND sd.author_id <> ALL(CAST(:excluded AS bigint[]))
                )
                ORDER BY d.id LIMIT :limit
            """),
            {"limit": limit, "run_id": run_id, "excluded": sorted(excluded_user_ids)},
        )
        return [CatalogDish(row.id, row.name) for row in rows]

    def list_dishes(
        self,
        run_id: int,
        page: PageRequest,
        viewer_id: int | None = None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> RepositoryPage[TrendingDish]:
        scope = f"trending-dishes:{viewer_id}"
        key: TrendingCursor | None = None
        if page.after is not None:
            decoded = self._codec.decode(page.after, "TRENDING", run_id=run_id, scope=scope)
            if not isinstance(decoded, TrendingCursor):
                raise ValidationError("Con trỏ không hợp lệ.")
            key = decoded
        statement = text("""
            SELECT s.dish_id, d.name, s.score
            FROM trending_dish_snapshots s JOIN rm_dishes d ON d.id=s.dish_id
            WHERE s.run_id=:run_id AND EXISTS (
                SELECT 1 FROM trending_post_snapshots ps
                JOIN search_documents sd ON sd.post_id=ps.post_id
                WHERE ps.run_id=s.run_id AND sd.dish_id=s.dish_id AND NOT sd.is_hidden
                AND sd.author_id <> ALL(CAST(:blocked_user_ids AS bigint[]))
            ) AND (CAST(:after_score AS numeric) IS NULL
                   OR (s.score,s.dish_id)<(:after_score,:after_id))
            ORDER BY s.score DESC,s.dish_id DESC LIMIT :limit
        """)
        rows = (
            self._session.execute(
                statement,
                {
                    "run_id": run_id,
                    "blocked_user_ids": list(excluded_user_ids),
                    "after_score": key.score if key else None,
                    "after_id": key.target_id if key else None,
                    "limit": page.first + 1,
                },
            )
            .mappings()
            .all()
        )
        items = [TrendingDish(int(r["dish_id"]), str(r["name"]), Decimal(r["score"])) for r in rows]
        return RepositoryPage.from_rows(
            items,
            page,
            lambda item: self._codec.encode_trending(run_id, item.score, item.dish_id, scope=scope),
        )

    def list_posts(
        self,
        run_id: int,
        page: PageRequest,
        viewer_id: int | None = None,
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> RepositoryPage[TrendingPostItem]:
        """List ranked posts from a trending run using Discovery read models."""
        scope = f"trending-posts:{viewer_id}"
        key: TrendingCursor | None = None
        if page.after is not None:
            decoded = self._codec.decode(page.after, "TRENDING", run_id=run_id, scope=scope)
            if not isinstance(decoded, TrendingCursor):
                raise ValidationError("Con trỏ không hợp lệ.")
            key = decoded
        statement = text("""
            SELECT ps.post_id, ps.score
            FROM trending_post_snapshots ps
            JOIN search_documents sd ON sd.post_id = ps.post_id
            WHERE ps.run_id = :run_id
              AND NOT sd.is_hidden
              AND sd.author_id <> ALL(CAST(:blocked_user_ids AS bigint[]))
              AND (CAST(:after_score AS numeric) IS NULL
                   OR (ps.score, ps.post_id) < (:after_score, :after_id))
            ORDER BY ps.score DESC, ps.post_id DESC
            LIMIT :limit
        """)
        rows = (
            self._session.execute(
                statement,
                {
                    "run_id": run_id,
                    "blocked_user_ids": list(excluded_user_ids),
                    "after_score": key.score if key else None,
                    "after_id": key.target_id if key else None,
                    "limit": page.first + 1,
                },
            )
            .mappings()
            .all()
        )
        items = [TrendingPostItem(int(r["post_id"]), Decimal(r["score"])) for r in rows]
        return RepositoryPage.from_rows(
            items,
            page,
            lambda item: self._codec.encode_trending(run_id, item.score, item.post_id, scope=scope),
        )
