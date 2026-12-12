"""Single-shot J1-compatible command; schedule externally, never spawn a worker per API process."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine

from tomateto.services.content.business.cleanup_worker import (
    CleanupSettings,
    MediaCleanupWorker,
)
from tomateto.services.content.integration.media_storage import LocalMediaStorage


def main() -> None:
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    try:
        settings = CleanupSettings(
            grace=timedelta(seconds=int(os.environ.get("MEDIA_CLEANUP_GRACE_SECONDS", "3600")))
        )
        worker = MediaCleanupWorker(
            engine, LocalMediaStorage(Path(os.environ.get("MEDIA_ROOT", "uploads/media"))), settings
        )
        completed = worker.run(datetime.now(UTC))
        print(json.dumps({"job": "cleanupOrphanMedia", "completed": completed}))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
