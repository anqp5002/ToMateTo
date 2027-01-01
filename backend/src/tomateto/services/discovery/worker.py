"""Standalone background worker for Discovery's `refreshTrendingSnapshot` job."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from threading import Event as ThreadEvent
from typing import Protocol

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.job_lock import JobLock
from tomateto.service_kit.principal import TEST_KEY
from tomateto.service_kit.run_relay import build_schema_session_factory
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.business.taste_analyzer import TasteAnalyzerService
from tomateto.services.discovery.business.taste_browse import (
    HttpSocialInteractionsReconciler,
    refresh_taste_snapshot,
)
from tomateto.services.discovery.business.taste_detail import TastePostSource
from tomateto.services.discovery.business.taste_ingestion import ingest_post_sources_with_model
from tomateto.services.discovery.business.trending_service import (
    TrendingJobSkippedError,
    TrendingService,
)
from tomateto.services.discovery.dataaccess.taste_repository import SqlTasteRepository

JOB_NAME = "refreshTrendingSnapshot"
TASTE_JOB_NAME = "refreshTasteSnapshot"
logger = logging.getLogger(__name__)


class JobStatus(str, Enum):
    """Outcome of a single scheduled job execution."""

    SUCCESS = "SUCCESS"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class JobResult:
    """Execution summary returned by `run_refresh_trending_snapshot`."""

    status: JobStatus
    processed: int


class AdvisoryLock(Protocol):
    """Advisory lock contract matching `service_kit.job_lock.JobLock`."""

    def acquire(self, name: str) -> AbstractContextManager[bool]: ...


def run_refresh_trending_snapshot(
    session_factory: Callable[[], Session],
    *,
    lock: AdvisoryLock | None = None,
    now: datetime | None = None,
    tags_enabled: bool = False,
    trending_service_factory: Callable[[Session], TrendingService] | None = None,
) -> JobResult:
    """Acquire `pg_try_advisory_lock` and publish a trending snapshot from local read models."""
    active_lock: AdvisoryLock = lock or JobLock(session_factory)
    target_now = now or datetime.now(UTC)
    result = JobResult(JobStatus.FAILED, 0)

    try:
        with active_lock.acquire(JOB_NAME) as acquired:
            if not acquired:
                result = JobResult(JobStatus.SKIPPED, 0)
            else:
                session = session_factory()
                try:
                    service = (
                        trending_service_factory(session)
                        if trending_service_factory is not None
                        else TrendingService(session, tags_enabled=tags_enabled)
                    )
                    processed = service.refresh_trending_snapshot(target_now)
                    result = JobResult(JobStatus.SUCCESS, processed)
                except TrendingJobSkippedError:
                    result = JobResult(JobStatus.SKIPPED, 0)
                finally:
                    session.close()
    except Exception:
        result = JobResult(JobStatus.FAILED, 0)

    logger.info(
        "job=%s status=%s processed=%d",
        JOB_NAME,
        result.status.value,
        result.processed,
    )
    return result


def _build_social_reconciler() -> HttpSocialInteractionsReconciler | None:
    social_url = os.environ.get("SOCIAL_SERVICE_URL", "").strip()
    if not social_url:
        return None
    raw_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    key = raw_key.encode("utf-8") if raw_key else TEST_KEY
    client = InternalClient(social_url, timeout_s=0.3, signing_key=key)
    return HttpSocialInteractionsReconciler(client, service="taste")


def run_refresh_taste_snapshot(
    session_factory: Callable[[], Session],
    *,
    lock: AdvisoryLock | None = None,
    clock: Clock | None = None,
    social_reconciler: Callable[
        [Sequence[tuple[int, int]]], dict[tuple[int, int], tuple[bool, bool]]
    ]
    | None = None,
    analyzer: TasteAnalyzerService | None = None,
    sources: Sequence[TastePostSource] | None = None,
    author_ids: dict[int, int] | None = None,
) -> JobResult:
    """Acquire the advisory lock, optionally ingest via V3.3, and publish the taste snapshot."""
    active_lock: AdvisoryLock = lock or JobLock(session_factory)
    active_clock = clock or Clock()
    reconciler = social_reconciler if social_reconciler is not None else _build_social_reconciler()
    result = JobResult(JobStatus.FAILED, 0)

    try:
        with active_lock.acquire(TASTE_JOB_NAME) as acquired:
            if not acquired:
                result = JobResult(JobStatus.SKIPPED, 0)
            else:
                session = session_factory()
                try:
                    store = SqlTasteRepository(session)
                    post_meta: dict[int, tuple[int | None, str | None]] | None = None
                    if sources:
                        active_analyzer = analyzer or TasteAnalyzerService.from_env()
                        owns_analyzer = analyzer is None
                        try:
                            ingest_post_sources_with_model(
                                store,
                                sources,
                                active_analyzer,
                                clock=active_clock,
                                author_ids=author_ids,
                            )
                        finally:
                            if owns_analyzer:
                                active_analyzer.close()
                        post_meta = {
                            s.post_id: (s.restaurant_id, s.recipe_version) for s in sources
                        }
                    policy = refresh_taste_snapshot(
                        store,
                        clock=active_clock,
                        post_meta=post_meta,
                        social_reconciler=reconciler,
                    )
                    session.commit()
                    rows_count = int(policy.metrics_json.get("snapshotRows", 0))
                    result = JobResult(JobStatus.SUCCESS, rows_count)
                finally:
                    session.close()
    except Exception:
        result = JobResult(JobStatus.FAILED, 0)

    logger.info(
        "job=%s status=%s processed=%d",
        TASTE_JOB_NAME,
        result.status.value,
        result.processed,
    )
    return result


def run_worker_loop(
    session_factory: Callable[[], Session],
    *,
    interval_s: float = 300.0,
    stop_event: ThreadEvent | None = None,
    lock: AdvisoryLock | None = None,
    clock: Clock | None = None,
    tags_enabled: bool = False,
    job: str = "trending",
) -> None:
    """Continuously run selected Discovery snapshot jobs until `stop_event` is set."""
    stopper = stop_event or ThreadEvent()
    active_clock = clock or Clock()
    while not stopper.is_set():
        if job in {"trending", "all"}:
            run_refresh_trending_snapshot(
                session_factory,
                lock=lock,
                now=active_clock.now(),
                tags_enabled=tags_enabled,
            )
        if job in {"taste", "all"}:
            run_refresh_taste_snapshot(
                session_factory,
                lock=lock,
                clock=active_clock,
            )
        stopper.wait(interval_s)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Discovery background snapshot workers.")
    parser.add_argument(
        "--job",
        choices=("trending", "taste", "all"),
        default="trending",
        help="Snapshot job to run: trending (default), taste (H4), or all.",
    )
    parser.add_argument(
        "--schema",
        default=os.environ.get("DISCOVERY_DB_SCHEMA") or "discovery",
        help="PostgreSQL schema for search_path (defaults to discovery).",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override database URL (defaults to DATABASE_URL / DATABASE_URL_TEST).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=300.0,
        help="Seconds between refresh cycles when running continuously.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single refreshTrendingSnapshot cycle and exit.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    session_factory_override: Callable[[], Session] | None = None,
    lock: AdvisoryLock | None = None,
    stop_event: ThreadEvent | None = None,
) -> int:
    """CLI entrypoint for Discovery's `refreshTrendingSnapshot` worker."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    tags_enabled = AssistantConfig.from_env().tags_enabled
    engine: Engine | None = None
    sf = session_factory_override
    if sf is None:
        engine, sf = build_schema_session_factory(
            database_url=args.database_url,
            schema=args.schema,
        )

    try:
        if args.once:
            ok = True
            if args.job in {"trending", "all"}:
                t_res = run_refresh_trending_snapshot(
                    sf,
                    lock=lock,
                    tags_enabled=tags_enabled,
                )
                ok = ok and t_res.status in {JobStatus.SUCCESS, JobStatus.SKIPPED}
            if args.job in {"taste", "all"}:
                taste_res = run_refresh_taste_snapshot(sf, lock=lock)
                ok = ok and taste_res.status in {JobStatus.SUCCESS, JobStatus.SKIPPED}
            return 0 if ok else 1
        run_worker_loop(
            sf,
            interval_s=args.interval,
            stop_event=stop_event,
            lock=lock,
            tags_enabled=tags_enabled,
            job=args.job,
        )
    except KeyboardInterrupt:
        logger.info("discovery_worker_stopped job=%s", JOB_NAME)
    finally:
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
