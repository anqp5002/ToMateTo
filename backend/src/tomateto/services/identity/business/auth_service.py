"""Password login and rotating, device-scoped sessions."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.device_login_limit import DeviceLoginLimit
from tomateto.services.identity.business.password_policy import PasswordPolicy
from tomateto.services.identity.business.session_token_service import (
    LEGACY_SECONDS,
    SessionTokenService,
    unauthenticated,
)
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.refresh_repository import RefreshRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository
from tomateto.services.identity.domain.refresh_session import RefreshSession
from tomateto.services.identity.domain.user import User

REFRESH_SECONDS = 14 * 24 * 60 * 60


@dataclass(frozen=True)
class AuthResult:
    user: User
    token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    refresh_expires_in_seconds: int


class AuthService:
    def __init__(
        self,
        session: Session,
        config: IdentityConfig,
        clock: Clock,
        dummy_hash: str,
        *,
        on_revoked: Callable[[UUID, datetime], None] | None = None,
    ) -> None:
        self.on_revoked = on_revoked
        self.accounts = AccountRepository(session)
        self.refreshes = RefreshRepository(session)
        self.revocations = SessionRepository(session)
        self.transaction = TransactionManager(session)
        self.passwords = PasswordPolicy()
        self.tokens = SessionTokenService(config, clock)
        self.clock = clock
        self.dummy_hash = dummy_hash

    def issue(
        self, user: User, *, session_id: UUID | None = None, expires_at: datetime | None = None
    ) -> AuthResult:
        session_id = session_id or uuid4()
        now = self.clock.now()
        expires_at = expires_at or now + timedelta(seconds=REFRESH_SECONDS)
        access = self.tokens.issue(user, session_id=session_id)
        refresh = secrets.token_urlsafe(32)
        self.refreshes.add(
            RefreshSession(
                token_hash=sha256(refresh.encode()).hexdigest(),
                session_id=session_id,
                user_id=user.id,
                token_version=user.token_version,
                expires_at=expires_at,
                access_expires_at=access.expires_at,
            )
        )
        return AuthResult(
            user, access.raw, refresh, max(1, int((expires_at - now).total_seconds()))
        )

    def login(
        self,
        identifier: str,
        password: str,
        reserve: Callable[[str], None],
        *,
        device_id: str | None = None,
        device_limit: DeviceLoginLimit | None = None,
    ) -> AuthResult:
        def authenticate() -> AuthResult:
            candidate = self.accounts.find_by_login(identifier)
            account = candidate.email_normalized if candidate else identifier.strip().casefold()
            key = device_limit.key(device_id, account) if device_limit is not None else None
            if device_limit is not None and key is not None:
                device_limit.check(key)
            reserve(account)
            user = self.accounts.find_by_id(candidate.id, for_update=True) if candidate else None
            if device_limit is not None and key is not None:
                device_limit.check(key)
            matches = self.passwords.verify(
                password, user.password_hash if user else self.dummy_hash
            )
            if not matches or user is None or not user.is_active:
                if device_limit is not None and key is not None:
                    device_limit.failed(key)
                raise AuthorizationError("Email hoặc mật khẩu chưa đúng.", code=UNAUTHENTICATED)
            if device_limit is not None and key is not None:
                device_limit.succeeded(key)
            return self.issue(user)

        return self.transaction.run(authenticate)

    def _revoke_family(
        self, session_id: UUID, user_id: int, now: datetime, *, fallback: datetime | None = None
    ) -> None:
        expiry = self.refreshes.revoke_family(session_id, now) or fallback
        if expiry is None or expiry <= now:
            return
        self.revocations.revoke(session_id, user_id, expiry)
        # A rollback must not evict a valid session at the Edge.
        callback = self.on_revoked
        if callback is not None:
            self.transaction.after_commit(lambda: callback(session_id, expiry))

    def refresh(self, token: str) -> AuthResult:
        def rotate() -> AuthResult | None:
            candidate = self.refreshes.find(token)
            if candidate is None:
                return None
            user = self.accounts.find_by_id(candidate.user_id, for_update=True)
            record = self.refreshes.find(token)
            now = self.clock.now()
            if (
                record is None
                or user is None
                or not user.is_active
                or user.token_version != record.token_version
                or record.revoked_at is not None
                or record.expires_at <= now
            ):
                return None
            if record.rotated_at is not None:
                self._revoke_family(record.session_id, user.id, now)
                return None
            record.rotated_at = now
            return self.issue(user, session_id=record.session_id, expires_at=record.expires_at)

        result = self.transaction.run(rotate)
        if result is None:
            raise unauthenticated()
        return result

    def logout(
        self, access: str | None, refresh: str | None = None, *, principal: Principal | None = None
    ) -> None:
        def revoke() -> None:
            if refresh is not None:
                record = self.refreshes.find(refresh)
                if record is None:
                    raise unauthenticated()
                self.accounts.find_by_id(record.user_id, for_update=True)
                self._revoke_family(record.session_id, record.user_id, self.clock.now())
                return
            now = self.clock.now()
            if access is not None:
                claims = self.tokens.parse(access)
                uid, session_id, expiry = claims.subject, claims.jti, claims.expires_at
            elif principal is not None:
                # Older sessions have no refresh record or expiry in x-principal.
                uid, session_id = principal.user_id, principal.jti
                expiry = now + timedelta(seconds=LEGACY_SECONDS)
            else:
                raise unauthenticated()
            self.accounts.find_by_id(uid, for_update=True)
            self._revoke_family(session_id, uid, now, fallback=expiry)

        self.transaction.run(revoke)
