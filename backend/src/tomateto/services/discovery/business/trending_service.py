"""Read and publish trending snapshots using the shared transaction boundary."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from tomateto.service_kit.errors import FieldError, ValidationError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.discovery.dataaccess.page import RepositoryPage
from tomateto.services.discovery.dataaccess.ranked_cursor import RankedCursorCodec, TrendingCursor
from tomateto.services.discovery.dataaccess.trending_repository import (
    SnapshotScore,
    TrendingDish,
    TrendingPostItem,
    TrendingSnapshotRepository,
)
from tomateto.services.discovery.domain.trending import TrendingRun


class TrendingJobSkippedError(Exception):
    """The same or a newer snapshot is already being published."""


@dataclass(frozen=True)
class TrendingResult:
    state: str
    page: RepositoryPage[TrendingDish]


@dataclass(frozen=True)
class TrendingPostsResult:
    run_id: int | None
    page: RepositoryPage[TrendingPostItem]


class TrendingService:
    def __init__(self, session: Session, *, tags_enabled: bool = False) -> None:
        self._repository = TrendingSnapshotRepository(session)
        self._transaction = TransactionManager(session)
        self._codec = RankedCursorCodec()
        # The T23 scoring proposal remains disabled until Q15 is agreed.
        self._tags_enabled = tags_enabled

    def get_trending(
        self, page: PageRequest, viewer_id: int | None, *, excluded_user_ids: frozenset[int]
    ) -> TrendingResult:
        if page.after is None:
            run = self._repository.latest_run()
        else:
            key = self._codec.decode(page.after, "TRENDING", scope=f"trending-dishes:{viewer_id}")
            if not isinstance(key, TrendingCursor):
                raise self._invalid_cursor()
            run = self._repository.find_run(key.run_id)
            if run is None:
                raise self._invalid_cursor()
        if run is None:
            return TrendingResult("WAITING", RepositoryPage([], False))
        return TrendingResult(
            "READY",
            self._repository.list_dishes(
                run.id, page, viewer_id, excluded_user_ids=excluded_user_ids
            ),
        )

    def list_trending_posts(
        self,
        run_id: int | None,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> TrendingPostsResult:
        """Return ranked post IDs and scores for a published trending run."""
        if page.after is not None:
            key = self._codec.decode(
                page.after,
                "TRENDING",
                run_id=run_id,
                scope=f"trending-posts:{viewer_id}",
            )
            if not isinstance(key, TrendingCursor):
                raise self._invalid_cursor()
            run = self._repository.find_run(key.run_id)
            if run is None:
                raise self._invalid_cursor()
        elif run_id is not None:
            run = self._repository.find_run(run_id)
        else:
            run = self._repository.latest_run()
        if run is None:
            return TrendingPostsResult(None, RepositoryPage([], False))
        return TrendingPostsResult(
            run.id,
            self._repository.list_posts(
                run.id, page, viewer_id, excluded_user_ids=excluded_user_ids
            ),
        )

    @staticmethod
    def _invalid_cursor() -> ValidationError:
        message = "Không thể tải trang tiếp. Vui lòng tải lại."
        return ValidationError(
            message, field_errors=(FieldError("page.after", "CURSOR_INVALID", message),)
        )

    def refresh_trending_snapshot(self, now: datetime) -> int:
        if now.utcoffset() is None:
            raise ValueError("Thời điểm tính xu hướng phải có múi giờ.")
        return self._transaction.run(lambda: self._publish(now))

    def _publish(self, end_at: datetime) -> int:
        repo = self._repository
        if not repo.try_lock_for_publish():
            raise TrendingJobSkippedError()
        newest = repo.latest_window_end()
        if newest is not None and newest >= end_at:
            raise TrendingJobSkippedError()
        scores = repo.compute_scores(end_at)
        tags = (
            sorted({tag for item in scores for tag in item.tag_ids}) if self._tags_enabled else []
        )
        if not repo.lock_publication_targets(scores, tags):
            raise TrendingJobSkippedError()
        dish_scores: dict[int, Decimal] = defaultdict(Decimal)
        tag_scores: dict[int, Decimal] = defaultdict(Decimal)
        for item in scores:
            dish_scores[item.dish_id] += item.dish_score
            if self._tags_enabled:
                for tag in item.tag_ids:
                    tag_scores[tag] += item.dish_score
        repo.publish(
            TrendingRun(
                window_start=end_at - timedelta(days=7), window_end=end_at, formula_version="v1-7d"
            ),
            [SnapshotScore(item.post_id, item.post_score) for item in scores],
            [SnapshotScore(key, value) for key, value in sorted(dish_scores.items())],
            [SnapshotScore(key, value) for key, value in sorted(tag_scores.items())],
        )
        return len(scores) + len(dish_scores) + len(tag_scores)
