"""One cleanup worker across the deployment; PostgreSQL advisory lock prevents overlapping runs."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Engine, select, text, update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import media_assets
from tomateto.services.content.business.contracts import MediaStorage
from tomateto.services.content.dataaccess.media_cleanup_repo import MediaCleanupRepository
from tomateto.services.content.dataaccess.media_upload_repo import MediaUploadRepository

logger = logging.getLogger(__name__)
LOCK_KEY = 420024  # Stable namespace for Content cleanup; not a secret or per-process key.


@dataclass(frozen=True)
class CleanupSettings:
    grace: timedelta = timedelta(hours=1)
    batch_size: int = 50

    def __post_init__(self) -> None:
        if self.grace < timedelta() or self.batch_size < 1:
            raise ValueError("Invalid cleanup settings")


class MediaCleanupWorker:
    def __init__(
        self, engine: Engine, storage: MediaStorage, settings: CleanupSettings | None = None
    ) -> None:
        self.engine, self.storage = engine, storage
        self.settings = settings or CleanupSettings()

    def run(self, now: datetime, *, after_enqueue: Callable[[], None] | None = None) -> int:
        if now.tzinfo is None:
            raise ValueError("Use UTC-aware time")
        # Dedicated lock connection, committed before provider calls. No open transaction on I/O.
        with self.engine.connect() as lock:
            acquired = lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY})
            lock.commit()
            if not acquired:
                return 0
            try:
                with Session(self.engine) as session, session.begin():
                    ids = list(
                        session.scalars(
                            select(media_assets.c.id)
                            .where(
                                media_assets.c.state == "PENDING",
                                media_assets.c.expires_at <= now - self.settings.grace,
                            )
                            .order_by(media_assets.c.id)
                            .limit(self.settings.batch_size)
                            .with_for_update()
                        )
                    )
                    # READ COMMITTED rechecks the WHERE after waiting on an attaching transaction.
                    if ids:
                        session.execute(
                            update(media_assets)
                            .where(media_assets.c.id.in_(ids))
                            .values(state="DELETE_PENDING")
                        )
                        MediaCleanupRepository(session).enqueue(ids)
                if after_enqueue:
                    # Observation point: after commit, before provider I/O.
                    after_enqueue()
                with Session(self.engine) as session:
                    due = MediaCleanupRepository(session).list_due(now, self.settings.batch_size)
                    # Validate each asset before leaving this read transaction.
                    assets = {
                        row["id"]: dict(row)
                        for row in session.execute(
                            select(media_assets).where(
                                media_assets.c.id.in_([job.media_id for job in due])
                            )
                        ).mappings()
                    }
                completed = 0
                for job in due:
                    asset = assets.get(job.media_id)
                    if asset is None or asset["state"] != "DELETE_PENDING":
                        continue
                    try:
                        self.storage.remove(str(asset["storage_key"]))
                    except Exception:
                        with Session(self.engine) as session, session.begin():
                            # Incremented attempts: first failure schedules 10 minutes.
                            delay = timedelta(minutes=5 * 2 ** min(job.attempts + 1, 8))
                            MediaCleanupRepository(session).record_failure(
                                job.id, now + delay, "MEDIA_DELETE_FAILED"
                            )
                        logger.warning("media_cleanup_retry", extra={"job_id": job.id})
                        continue
                    with Session(self.engine) as session, session.begin():
                        MediaUploadRepository(session).mark_deleted(job.media_id, now)
                        MediaCleanupRepository(session).mark_completed(job.id, now)
                    completed += 1
                logger.info("media_cleanup_done", extra={"completed": completed})
                return completed
            finally:
                lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
                lock.commit()
