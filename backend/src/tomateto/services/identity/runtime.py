"""Process-owned dependencies for Identity GraphQL operations."""

import os
import secrets

from fastapi import FastAPI

from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.device_login_limit import DeviceLoginLimit
from tomateto.services.identity.business.password_policy import PasswordBlocklist, PasswordPolicy
from tomateto.services.identity.business.recovery_rate_limit import RecoveryRateLimit
from tomateto.services.identity.recovery_email import SmtpRecoveryEmail


def configure_identity(application: FastAPI, config: IdentityConfig | None = None) -> None:
    config = config or IdentityConfig.from_env()
    state = application.state
    state.identity_config = config
    state.dummy_hash = PasswordPolicy().hash(secrets.token_urlsafe(32))
    state.recovery_email = SmtpRecoveryEmail.from_env()
    state.password_blocklist = PasswordBlocklist.from_file(os.getenv("PASSWORD_BLOCKLIST_FILE"))
    state.login_limiter = RecoveryRateLimit(config.otp_pepper, 5, 300, 30)
    state.device_login_limit = DeviceLoginLimit(config.otp_pepper)
    state.registration_limiter = RecoveryRateLimit(config.otp_pepper, 3, 3600, 30)
    state.registration_username_limiter = RecoveryRateLimit(config.otp_pepper, 60, 60)
    state.recovery_limiter = RecoveryRateLimit(
        config.otp_pepper,
        limit=int(os.getenv("RECOVERY_SEND_LIMIT", "3")),
        window_seconds=int(os.getenv("RECOVERY_SEND_WINDOW_SECONDS", "3600")),
    )
