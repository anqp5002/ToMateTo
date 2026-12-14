"""Verify the shared runner's real outer lock with PostgreSQL."""

from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from tomateto.bootstrap.worker_scope import WorkerScope
from tomateto.service_kit.job_lock import JobLock
from tomateto.worker.background_job_runner import BackgroundJobRunner, JobStatus


def test_runner_skips_when_another_worker_holds_the_job_lock(db_engine: Engine) -> None:
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    lock = JobLock(factory)
    runner = BackgroundJobRunner(lock, lambda: WorkerScope(factory()))
    with lock.acquire("refreshTrendingSnapshot") as acquired:
        assert acquired
        result = runner.run_scheduled_job("refreshTrendingSnapshot")
    assert result.status is JobStatus.SKIPPED
    assert result.processed == 0
