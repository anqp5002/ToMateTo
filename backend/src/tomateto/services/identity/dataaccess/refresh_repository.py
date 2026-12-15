from datetime import datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tomateto.services.identity.domain.refresh_session import RefreshSession


class RefreshRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def find(self, token: str) -> RefreshSession | None:
        if len(token) != 43:
            return None
        digest = sha256(token.encode("utf-8")).hexdigest()
        return self._session.scalar(
            select(RefreshSession)
            .where(RefreshSession.token_hash == digest)
            .execution_options(populate_existing=True)
        )

    def add(self, record: RefreshSession) -> None:
        self._session.add(record)
        self._session.flush()

    def revoke_family(self, session_id: UUID, now: datetime) -> datetime | None:
        self._session.execute(
            update(RefreshSession)
            .where(RefreshSession.session_id == session_id, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        return self._session.scalar(
            select(func.max(RefreshSession.access_expires_at)).where(
                RefreshSession.session_id == session_id
            )
        )

    def revoke_all(self, user_id: int, now: datetime) -> None:
        self._session.execute(
            update(RefreshSession)
            .where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
