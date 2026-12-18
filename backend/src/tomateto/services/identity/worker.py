"""Background worker jobs owned by Identity (reset requests & revocations cleanup)."""

from __future__ import annotations

import argparse
import json
import logging
import os
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, Protocol

from sqlalchemy.orm import Session

from tomateto.service_kit.db import make_engine, resolve_database_url
from tomateto.service_kit.db import session_factory as build_session_factory
from tomateto.service_kit.job_lock import JobLock
from tomateto.services.identity.dataaccess.password_reset_repository import PasswordResetRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository

PURGE_RESET_REQUESTS_JOB: Final[str] = "purgeExpiredResetRequests"
PURGE_REVOCATIONS_JOB: Final[str] = "purgeExpiredRevocations"

logger = logging.getLogger(__name__)


class LockProtocol(Protocol):
    """Advisory lock protocol matching `service_kit.job_lock.JobLock`."""

    def acquire(self, name: str) -> AbstractContextManager[bool]: ...


@dataclass(frozen=True, slots=True)
class IdentityJobResult:
    """Execution summary for a scheduled Identity maintenance job."""

    job: str
    status: Literal["SUCCESS", "SKIPPED", "FAILED"]
    processed: int


def _run_locked_purge(
    job_name: str,
    session_factory: Callable[[], Session],
    purge_fn: Callable[[Session, datetime], int],
    *,
    now: datetime | None = None,
    lock: LockProtocol | None = None,
) -> IdentityJobResult:
    resolved_now = now or datetime.now(UTC)
    if resolved_now.tzinfo is None:
        raise ValueError("Use UTC-aware time.")
    resolved_lock = lock or JobLock(session_factory)
    result = IdentityJobResult(job=job_name, status="FAILED", processed=0)
    try:
        with resolved_lock.acquire(job_name) as acquired:
            if not acquired:
                result = IdentityJobResult(job=job_name, status="SKIPPED", processed=0)
            else:
                session = session_factory()
                try:
                    processed = purge_fn(session, resolved_now)
                    session.commit()
                    result = IdentityJobResult(job=job_name, status="SUCCESS", processed=processed)
                except Exception:
                    session.rollback()
                    raise
                finally:
                    session.close()
    except Exception:
        result = IdentityJobResult(job=job_name, status="FAILED", processed=0)
    logger.info("job=%s status=%s processed=%d", result.job, result.status, result.processed)
    return result


def purge_expired_reset_requests(
    session_factory: Callable[[], Session],
    *,
    now: datetime | None = None,
    lock: LockProtocol | None = None,
) -> IdentityJobResult:
    """Purge expired, consumed, or invalidated `password_resets` rows under advisory lock."""
    return _run_locked_purge(
        PURGE_RESET_REQUESTS_JOB,
        session_factory,
        lambda session, ts: PasswordResetRepository(session).purge_expired(ts),
        now=now,
        lock=lock,
    )


def purge_expired_revocations(
    session_factory: Callable[[], Session],
    *,
    now: datetime | None = None,
    lock: LockProtocol | None = None,
) -> IdentityJobResult:
    """Prune expired `identity.revoked_tokens` rows under PostgreSQL advisory lock."""
    return _run_locked_purge(
        PURGE_REVOCATIONS_JOB,
        session_factory,
        lambda session, ts: SessionRepository(session).prune(ts),
        now=now,
        lock=lock,
    )


def run_all(
    session_factory: Callable[[], Session],
    *,
    now: datetime | None = None,
    lock: LockProtocol | None = None,
) -> list[IdentityJobResult]:
    """Run both Identity purge jobs sequentially."""
    return [
        purge_expired_reset_requests(session_factory, now=now, lock=lock),
        purge_expired_revocations(session_factory, now=now, lock=lock),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for running Identity scheduled purge jobs."""
    parser = argparse.ArgumentParser(description="Run Identity background purge jobs.")
    parser.add_argument(
        "--job",
        choices=("all", PURGE_RESET_REQUESTS_JOB, PURGE_REVOCATIONS_JOB),
        default="all",
        help="Job to execute (default: all)",
    )
    parsed = parser.parse_args(list(argv) if argv is not None else None)

    engine = make_engine(resolve_database_url(os.getenv("DATABASE_URL")))
    factory = build_session_factory(engine)
    try:
        if parsed.job == PURGE_RESET_REQUESTS_JOB:
            results = [purge_expired_reset_requests(factory)]
        elif parsed.job == PURGE_REVOCATIONS_JOB:
            results = [purge_expired_revocations(factory)]
        else:
            results = run_all(factory)
        print(
            json.dumps(
                [{"job": r.job, "status": r.status, "processed": r.processed} for r in results]
            )
        )
        return 0 if all(r.status in {"SUCCESS", "SKIPPED"} for r in results) else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
