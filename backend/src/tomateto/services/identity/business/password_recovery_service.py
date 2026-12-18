"""Transactional OTP verification and single-use password reset."""

import hashlib
import logging
import re
import secrets
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import (
    UNAUTHENTICATED,
    AuthorizationError,
    FieldError,
    IntegrationError,
    ValidationError,
)
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.otp_service import OtpService
from tomateto.services.identity.business.password_policy import PasswordBlocklist, PasswordPolicy
from tomateto.services.identity.business.recovery_rate_limit import (
    IdentityRateLimitError,
    RecoveryRateLimit,
)
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.password_reset_repository import PasswordResetRepository
from tomateto.services.identity.dataaccess.refresh_repository import RefreshRepository
from tomateto.services.identity.domain.password_reset import PasswordReset
from tomateto.services.identity.recovery_email import RecoveryEmail

GRANT_SECONDS = 900
_logger = logging.getLogger(__name__)


def _normalized_email(value: str) -> str:
    email = value.strip()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        message = "Email không hợp lệ."
        raise ValidationError(
            message, field_errors=(FieldError("email", "EMAIL_INVALID", message),)
        )
    return email.casefold()


def _invalid_grant() -> AuthorizationError:
    message = "Quyền đặt lại mật khẩu đã hết hiệu lực."
    return AuthorizationError(
        message,
        code=UNAUTHENTICATED,
        field_errors=(FieldError("resetToken", "RESET_GRANT_INVALID", message),),
    )


class PasswordRecoveryService:
    def __init__(
        self,
        session: Session,
        config: IdentityConfig,
        clock: Clock,
        email: RecoveryEmail,
        limiter: RecoveryRateLimit,
        schedule: Callable[[Callable[[], None]], None],
        blocklist: PasswordBlocklist,
        *,
        on_version_changed: Callable[[int, int], None] | None = None,
    ) -> None:
        self.accounts = AccountRepository(session)
        self.requests = PasswordResetRepository(session)
        self.refreshes = RefreshRepository(session)
        self.transaction = TransactionManager(session)
        self.clock = clock
        self.otp = OtpService(config)
        self.email = email
        self.limiter = limiter
        self.schedule = schedule
        self.blocklist = blocklist
        self.on_version_changed = on_version_changed

    def _deliver(self, task: Callable[[], None]) -> None:
        def send_safely() -> None:
            try:
                task()
            except IntegrationError:
                _logger.warning("Recovery email delivery failed")

        self.schedule(send_safely)

    def request_reset(self, raw_email: str, address: str) -> None:
        email = _normalized_email(raw_email)
        wait = self.limiter.reserve(email, address)
        if wait is not None:
            raise IdentityRateLimitError(wait)
        code = self.otp.generate()
        otp_hash = self.otp.hash(code)

        def persist() -> str | None:
            account = self.accounts.find_by_email(email)
            user = self.accounts.find_by_id(account.id, for_update=True) if account else None
            if user is None or not user.is_active:
                return None
            now = self.clock.now()
            self.requests.invalidate_open_for_user(user.id, now)
            self.requests.create(
                PasswordReset(
                    user_id=user.id,
                    otp_hash=otp_hash,
                    created_at=now,
                    otp_expires_at=now + timedelta(minutes=10),
                )
            )
            return user.email

        recipient = self.transaction.run(persist)
        if recipient is not None:
            self._deliver(lambda: self.email.send_reset_code(recipient, code))

    def verify_otp(self, raw_email: str, code: str) -> str:
        email = _normalized_email(raw_email)

        def verify() -> str | None:
            account = self.accounts.find_by_email(email)
            user = self.accounts.find_by_id(account.id, for_update=True) if account else None
            if user is None or not user.is_active:
                return None
            request = self.requests.find_latest_by_email(email, for_update=True)
            now = self.clock.now()
            if request is None or not request.is_otp_valid(now):
                return None
            if not self.otp.verify(code, request.otp_hash):
                request.register_failed_attempt(now)
                return None
            token = secrets.token_urlsafe(32)
            request.verified_at = now
            request.reset_token_hash = hashlib.sha256(token.encode()).hexdigest()
            request.reset_expires_at = now + timedelta(seconds=GRANT_SECONDS)
            return token

        token = self.transaction.run(verify)
        if token is None:
            message = "Mã không hợp lệ hoặc đã hết hạn."
            raise ValidationError(
                message, field_errors=(FieldError("otp", "OTP_INVALID", message),)
            )
        return token

    def reset_password(self, token: str, password: str, confirmation: str) -> None:
        if password != confirmation:
            message = "Mật khẩu xác nhận chưa trùng khớp."
            raise ValidationError(
                message, field_errors=(FieldError("confirmPassword", "PASSWORD_MISMATCH", message),)
            )
        policy = PasswordPolicy()
        self.blocklist.validate(password, "newPassword")
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
            raise _invalid_grant()
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        candidate = self.requests.find_by_grant_hash(token_hash)
        if candidate is None:
            raise _invalid_grant()

        def persist() -> str:
            user = self.accounts.find_by_id(candidate.user_id, for_update=True)
            if user is None or not user.is_active:
                raise _invalid_grant()
            if not self.requests.consume(candidate.id, token_hash, self.clock.now()):
                raise _invalid_grant()
            if policy.verify(password, user.password_hash):
                # Rolling back leaves the grant available for a different password.
                message = "Mật khẩu mới phải khác mật khẩu gần nhất."
                raise ValidationError(
                    message,
                    field_errors=(FieldError("newPassword", "PASSWORD_REUSED", message),),
                )
            self.accounts.update_password(user.id, policy.hash(password))
            version = self.accounts.bump_token_version(user.id)
            callback = self.on_version_changed
            if callback is not None and version is not None:
                uid = user.id
                self.transaction.after_commit(lambda: callback(uid, version))
            self.refreshes.revoke_all(user.id, self.clock.now())
            self.requests.remove(candidate.id)
            return user.email

        recipient = self.transaction.run(persist)
        self._deliver(lambda: self.email.send_password_changed(recipient))
