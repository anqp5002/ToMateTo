"""Verify control of an email before creating an account and issuing a session."""

import hmac
import logging
import re
import secrets
from collections.abc import Callable
from datetime import timedelta
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import FieldError, IntegrationError, ValidationError
from tomateto.services.identity.business.auth_service import AuthResult, AuthService
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.otp_service import OtpService
from tomateto.services.identity.business.password_policy import PasswordBlocklist, PasswordPolicy
from tomateto.services.identity.domain.registration import PendingRegistration
from tomateto.services.identity.domain.user import User
from tomateto.services.identity.recovery_email import RecoveryEmail

_logger = logging.getLogger(__name__)


def normalize_email(raw: str) -> str:
    email = raw.strip()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        message = "Email không hợp lệ."
        raise ValidationError(
            message, field_errors=(FieldError("email", "EMAIL_INVALID", message),)
        )
    return email.casefold()


def validate_registration_username(raw: str) -> str:
    username = raw.strip()
    if re.fullmatch(r"[A-Za-z0-9_]{3,30}", username) is None:
        message = "Tên đăng nhập cần 3–30 ký tự, chỉ gồm chữ cái A–Z, số và dấu gạch dưới."
        raise ValidationError(
            message, field_errors=(FieldError("username", "USERNAME_INVALID", message),)
        )
    return username


def _otp_invalid() -> ValidationError:
    message = "Mã không hợp lệ hoặc đã hết hạn."
    return ValidationError(message, field_errors=(FieldError("otp", "OTP_INVALID", message),))


def _username_exists() -> ValidationError:
    message = "Tên đăng nhập đã được sử dụng. Vui lòng chọn tên khác."
    return ValidationError(
        message, field_errors=(FieldError("username", "USERNAME_EXISTS", message),)
    )


class RegistrationService:
    def __init__(
        self,
        session: Session,
        auth: AuthService,
        config: IdentityConfig,
        clock: Clock,
        blocklist: PasswordBlocklist,
        email: RecoveryEmail,
        schedule: Callable[[Callable[[], None]], None],
        on_registered: Callable[[Session, User], None],
    ) -> None:
        self.session = session
        self.auth = auth
        self.clock = clock
        self.blocklist = blocklist
        self.otp = OtpService(config)
        self.email = email
        self.schedule = schedule
        self.on_registered = on_registered

    def start(
        self, raw_email: str, password: str, confirmation: str, raw_name: str, raw_username: str
    ) -> str:
        normalized = normalize_email(raw_email)
        name = raw_name.strip()
        username = validate_registration_username(raw_username)
        if not name:
            message = "Vui lòng nhập tên hiển thị."
            raise ValidationError(
                message, field_errors=(FieldError("displayName", "REQUIRED", message),)
            )
        self.blocklist.validate(password, "password")
        if password != confirmation:
            message = "Mật khẩu nhập lại chưa khớp."
            raise ValidationError(
                message, field_errors=(FieldError("confirmPassword", "PASSWORD_MISMATCH", message),)
            )
        password_hash = PasswordPolicy().hash(password)
        code, ticket = self.otp.generate(), secrets.token_urlsafe(32)
        otp_hash, ticket_hash = self.otp.hash(code), sha256(ticket.encode()).hexdigest()

        def persist() -> bool:
            if self.auth.accounts.find_by_login(username) is not None:
                raise _username_exists()
            if self.auth.accounts.find_by_email(normalized) is not None:
                return False
            values = {
                "email": raw_email.strip(),
                "display_name": name,
                "username": username,
                "password_hash": password_hash,
                "otp_hash": otp_hash,
                "request_hash": ticket_hash,
                "expires_at": self.clock.now() + timedelta(minutes=10),
                "failed_attempts": 0,
            }
            self.session.execute(
                insert(PendingRegistration)
                .values(email_normalized=normalized, **values)
                .on_conflict_do_update(
                    index_elements=[PendingRegistration.email_normalized], set_=values
                )
            )
            return True

        if self.auth.transaction.run(persist):
            recipient = raw_email.strip()

            def send_safely() -> None:
                try:
                    self.email.send_registration_code(recipient, code)
                except IntegrationError:
                    _logger.warning("Registration email delivery failed")

            self.schedule(send_safely)
        return ticket

    def verify(self, email: str, otp: str, ticket: str) -> AuthResult:
        normalized = normalize_email(email)
        ticket_hash = sha256(ticket.encode()).hexdigest() if len(ticket) == 43 else ""

        def activate() -> AuthResult | None:
            request = self.session.scalar(
                select(PendingRegistration)
                .where(PendingRegistration.email_normalized == normalized)
                .with_for_update()
            )
            if (
                request is None
                or request.expires_at <= self.clock.now()
                or request.failed_attempts >= 5
                or request.username is None
                or not hmac.compare_digest(request.request_hash, ticket_hash)
            ):
                return None
            if not self.otp.verify(otp, request.otp_hash):
                request.failed_attempts += 1
                return None
            if self.auth.accounts.find_by_email(normalized) is not None:
                self.session.delete(request)
                return None
            username_normalized = request.username.casefold()
            if self.auth.accounts.find_by_login(username_normalized) is not None:
                raise _username_exists()
            user = User(
                email=request.email,
                email_normalized=normalized,
                display_name=request.display_name,
                username=request.username,
                username_normalized=username_normalized,
                password_hash=request.password_hash,
                public_profile_fields=["displayName", "avatarUrl", "bio"],
            )
            self.auth.accounts.save(user)
            self.on_registered(self.session, user)
            self.session.delete(request)
            return self.auth.issue(user)

        try:
            authenticated = self.auth.transaction.run(activate)
        except IntegrityError as error:
            diagnostic = getattr(error.orig, "diag", None)
            constraint = getattr(diagnostic, "constraint_name", None)
            if constraint == "uq_users_email_normalized":
                raise _otp_invalid() from None
            if constraint == "uq_users_username_normalized":
                raise _username_exists() from None
            raise
        if authenticated is None:
            raise _otp_invalid()
        return authenticated
