"""Content read side of Q04. Snapshot computation/publication remains Discovery's responsibility."""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import trending_runs
from tomateto.shared.pagination import TrendingCursor


@dataclass(frozen=True)
class ScoredPost:
    post_id: int
    score: Decimal


class SnapshotFeedReader:
    def __init__(self, session: Session) -> None:
        self.session = session

    def latest_run(self) -> int | None:
        value = self.session.scalar(
            select(trending_runs.c.id)
            .order_by(trending_runs.c.published_at.desc(), trending_runs.c.id.desc())
            .limit(1)
        )
        return int(value) if value is not None else None

    def exists(self, run_id: int) -> bool:
        return (
            self.session.scalar(select(trending_runs.c.id).where(trending_runs.c.id == run_id))
            is not None
        )

    def page(
        self,
        run_id: int,
        viewer: int | None,
        first: int,
        after: TrendingCursor | None,
        *,
        excluded_user_ids: Collection[int] = (),
    ) -> list[ScoredPost]:
        rows = self.session.execute(
            text("""
          SELECT s.post_id, s.score
          FROM trending_post_snapshots s
          JOIN posts p ON p.id = s.post_id
          WHERE s.run_id = :run
            AND NOT p.is_hidden
            AND NOT (p.user_id = ANY(CAST(:excluded_user_ids AS bigint[])))
            AND (CAST(:viewer AS bigint) IS NULL OR NOT EXISTS(
              SELECT 1 FROM user_blocks b
              WHERE (b.blocker_id = :viewer AND b.blocked_id = p.user_id)
                 OR (b.blocked_id = :viewer AND b.blocker_id = p.user_id)
            ))
            AND (CAST(:score AS numeric) IS NULL OR (s.score, s.post_id) < (:score, :post))
          ORDER BY s.score DESC, s.post_id DESC
          LIMIT :count
        """),
            {
                "run": run_id,
                "viewer": viewer,
                "excluded_user_ids": list(excluded_user_ids),
                "score": after.score if after else None,
                "post": after.target_id if after else None,
                "count": first + 1,
            },
        ).mappings()
        return [ScoredPost(int(row["post_id"]), Decimal(row["score"])) for row in rows]
