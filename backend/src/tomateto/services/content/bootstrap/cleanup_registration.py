"""J1 callback map; the scheduler/runner is supplied by Lead/BE, not by API startup."""

from collections.abc import Callable

from tomateto.services.content.business.cleanup_worker import MediaCleanupWorker
from tomateto.services.content.business.contracts import TimeSource


def cleanup_jobs(
    worker: MediaCleanupWorker, clock: TimeSource
) -> dict[str, Callable[[object], int]]:
    def cleanup(scope: object) -> int:
        # Short data transactions are opened independently of caller's worker scope.
        return worker.run(clock.now())

    return {"cleanupOrphanMedia": cleanup}
