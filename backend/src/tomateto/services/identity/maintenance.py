"""Remove expired Identity records in service-owned transactions."""

from datetime import datetime

from sqlalchemy import delete
from sqlalchemy.orm import Session

from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.identity.dataaccess.password_reset_repository import PasswordResetRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository
from tomateto.services.identity.domain.refresh_session import RefreshSession
from tomateto.services.identity.domain.registration import PendingRegistration


class IdentityMaintenance:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._transaction = TransactionManager(session)
        self._resets = PasswordResetRepository(session)
        self._sessions = SessionRepository(session)

    def purge_expired_reset_requests(self, now: datetime) -> int:
        def purge() -> int:
            expired = self._session.scalars(
                delete(PendingRegistration)
                .where(PendingRegistration.expires_at <= now)
                .returning(PendingRegistration.email_normalized)
            ).all()
            return self._resets.purge_expired(now) + len(expired)

        return self._transaction.run(purge)

    def purge_expired_revocations(self, now: datetime) -> int:
        def purge() -> int:
            expired = self._session.scalars(
                delete(RefreshSession)
                .where(RefreshSession.expires_at <= now, RefreshSession.access_expires_at <= now)
                .returning(RefreshSession.token_hash)
            ).all()
            return self._sessions.prune(now) + len(expired)

        return self._transaction.run(purge)
