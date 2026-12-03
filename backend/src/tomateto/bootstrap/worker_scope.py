"""One independently owned session and service set per worker execution."""

from datetime import datetime
from typing import Protocol

from sqlalchemy.orm import Session

from tomateto._stubs.transaction import TransactionManager
from tomateto.dataaccess.identity.password_reset_repository import PasswordResetRepository
from tomateto.dataaccess.identity.session_repository import SessionRepository
from tomateto.worker._job_stubs import (
    DiscoveryService,
    IdentityService,
    PasswordRecoveryService,
    PostLifecycleService,
)


class ClosableSession(Protocol):
    def close(self) -> None: ...


class IdentityMaintenance:
    def __init__(self, session: Session) -> None:
        self._transaction = TransactionManager(session)
        self._resets = PasswordResetRepository(session)
        self._sessions = SessionRepository(session)

    def purge_expired_reset_requests(self, now: datetime) -> int:
        return self._transaction.run(lambda: self._resets.purge_expired(now))

    def purge_expired_revocations(self, now: datetime) -> int:
        return self._transaction.run(lambda: self._sessions.prune(now))


class WorkerScope:
    def __init__(self, session: ClosableSession) -> None:
        self.session = session
        maintenance = IdentityMaintenance(session) if isinstance(session, Session) else None
        self.identity_service = maintenance if maintenance is not None else IdentityService()
        self.password_recovery_service = (
            maintenance if maintenance is not None else PasswordRecoveryService()
        )
        self.post_lifecycle_service = PostLifecycleService()
        self.discovery_service = DiscoveryService()

    def __enter__(self) -> "WorkerScope":
        return self

    def __exit__(self, *args: object) -> None:
        self.session.close()
