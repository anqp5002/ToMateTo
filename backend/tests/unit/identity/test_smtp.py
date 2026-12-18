"""Exercise Identity's production mail adapter without leaving the process."""

import secrets
import smtplib
import ssl
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from tomateto.service_kit.errors import IntegrationError
from tomateto.services.identity.app import create_identity_app
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.recovery_email import (
    OTP_EXPIRY,
    REGISTRATION_INSTRUCTION,
    RESET_INSTRUCTION,
    SmtpRecoveryEmail,
)


def test_identity_smtp_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    password = secrets.token_urlsafe()
    sender = "identity@example.invalid"
    recipient = "user@example.invalid"
    for key, value in {
        "EMAIL_SMTP_HOST": "smtp.example.invalid",
        "EMAIL_SMTP_PORT": "587",
        "EMAIL_FROM": sender,
        "EMAIL_SMTP_USERNAME": sender,
        "EMAIL_SMTP_PASSWORD": password,
        "EMAIL_TIMEOUT_SECONDS": "15",
    }.items():
        monkeypatch.setenv(key, value)
    app = create_identity_app(
        identity_config=IdentityConfig(secrets.token_hex(32), secrets.token_hex(32)),
    )
    with patch.object(smtplib, "SMTP", autospec=True) as fake, TestClient(app):
        adapter = app.state.recovery_email
        assert isinstance(adapter, SmtpRecoveryEmail)
        assert password not in repr(adapter)
        smtp = fake.return_value.__enter__.return_value
        for send, instruction in (
            (adapter.send_registration_code, REGISTRATION_INSTRUCTION),
            (adapter.send_reset_code, RESET_INSTRUCTION),
        ):
            code = f"{secrets.randbelow(1000000):06d}"
            send(recipient, code)
            fake.assert_called_with("smtp.example.invalid", 587, timeout=15)
            assert [c[0] for c in smtp.method_calls] == ["starttls", "login", "send_message"]
            ctx = smtp.starttls.call_args.kwargs["context"]
            assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
            smtp.login.assert_called_once_with(sender, password)
            message = smtp.send_message.call_args.args[0]
            assert str(message["To"]) == recipient
            assert code not in str(message["Subject"])
            for subtype in ("plain", "html"):
                body = message.get_body(preferencelist=(subtype,)).get_content()
                assert code in body and instruction in body and OTP_EXPIRY in body
            smtp.reset_mock()
        adapter.send_password_changed(recipient)
        assert "Mật khẩu" in str(smtp.send_message.call_args.args[0]["Subject"])
        smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"invalid")
        with pytest.raises(IntegrationError):
            adapter.send_reset_code(recipient, "000000")
        assert smtp.send_message.call_count == 1
