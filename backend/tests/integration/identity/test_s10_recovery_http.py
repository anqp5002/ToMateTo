import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from tests.integration.identity.test_s9_auth_http import (
    LOGIN,
    REFRESH,
    RegistrationMailbox,
    execute,
    register_account,
)
from tomateto.main import app
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.errors import IntegrationError
from tomateto.services.identity.business.recovery_rate_limit import RecoveryRateLimit
from tomateto.services.identity.domain.password_reset import PasswordReset
from tomateto.services.identity.domain.refresh_session import RefreshSession
from tomateto.services.identity.maintenance import IdentityMaintenance

pytest_plugins = ["db.testing"]


SEND = (
    "mutation($input: RequestPasswordResetInput!) {"
    " requestPasswordReset(input: $input) { accepted retryAfterSeconds } }"
)
RESEND = (
    "mutation($input: ResendResetOtpInput!) {"
    " resendResetOtp(input: $input) { accepted retryAfterSeconds } }"
)
VERIFY = (
    "mutation($input: VerifyPasswordResetOtpInput!) {"
    " verifyPasswordResetOtp(input: $input) { resetToken expiresInSeconds } }"
)
RESET = "mutation($input: ResetPasswordInput!) { resetPassword(input: $input) { success } }"


class TestMailbox(RegistrationMailbox):
    __test__ = False

    def __init__(self) -> None:
        super().__init__()
        self.codes: list[tuple[str, str]] = []
        self.changed: list[str] = []
        self.offline = False

    def send_reset_code(self, email: str, code: str) -> None:
        if self.offline:
            raise IntegrationError(f"{email} {code}")
        self.codes.append((email, code))

    def send_password_changed(self, email: str) -> None:
        self.changed.append(email)


@pytest.fixture
def browser(
    monkeypatch: pytest.MonkeyPatch, account_connection: Connection
) -> Iterator[tuple[TestClient, TestMailbox]]:
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("OTP_PEPPER", secrets.token_urlsafe(32))
    with TestClient(app) as client:
        mailbox = TestMailbox()
        app.state.graphql_session_factory = lambda: Session(
            bind=account_connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        app.state.recovery_email = mailbox
        app.state.recovery_limiter = RecoveryRateLimit("fixture", limit=3, window_seconds=3600)
        yield client, mailbox


def test_recovery_changes_password_and_invalidates_old_session(
    browser: tuple[TestClient, TestMailbox],
) -> None:
    client, mailbox = browser
    email = "recovery@example.test"
    password = "Aa" + secrets.token_urlsafe(12)
    registered = register_account(client, email, password)
    jwt = registered["accessToken"]
    second = execute(client, LOGIN, {"email": email, "password": password})["data"]["login"]
    assert execute(client, SEND, {"email": email})["data"]["requestPasswordReset"] == {
        "accepted": True,
        "retryAfterSeconds": None,
    }
    code = mailbox.codes[0][1]
    grant = execute(client, VERIFY, {"email": email.upper(), "otp": code})["data"][
        "verifyPasswordResetOtp"
    ]
    assert grant["expiresInSeconds"] == 900
    new_password = "Đổimật"  # noqa: S105 - six-character Unicode fixture
    change = {
        "resetToken": grant["resetToken"],
        "newPassword": new_password,
        "confirmPassword": new_password,
    }
    mismatched = execute(client, RESET, {**change, "confirmPassword": password})
    assert mismatched["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "PASSWORD_MISMATCH"
    for incomplete, expected in (
        ("Aa123", "PASSWORD_INVALID"),
        ("lowercaseonly123", "PASSWORD_CASE_REQUIRED"),
        ("UPPERCASEONLY123", "PASSWORD_CASE_REQUIRED"),
    ):
        rejected = execute(
            client, RESET, {**change, "newPassword": incomplete, "confirmPassword": incomplete}
        )
        error = rejected["errors"][0]["extensions"]
        assert error["code"] == "VALIDATION_FAILED"
        assert error["fieldErrors"][0]["field"] == "newPassword"
        assert error["fieldErrors"][0]["code"] == expected
    reused = execute(
        client, RESET, {**change, "newPassword": password, "confirmPassword": password}
    )
    error = reused["errors"][0]["extensions"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["fieldErrors"][0]["field"] == "newPassword"
    assert error["fieldErrors"][0]["code"] == "PASSWORD_REUSED"
    assert not mailbox.changed
    assert execute(client, "{ viewer { id } }", token=jwt)["data"]["viewer"]
    assert execute(client, RESET, change)["data"]["resetPassword"]["success"]
    assert mailbox.changed == [email]
    assert execute(client, RESET, change)["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    assert execute(client, "{ viewer { id } }", token=jwt)["errors"][0]["extensions"]["code"] == (
        "UNAUTHENTICATED"
    )
    for session in (registered, second):
        assert execute(client, REFRESH, session["refreshToken"])["errors"]
    assert "errors" in execute(client, LOGIN, {"email": email, "password": password})
    assert execute(client, LOGIN, {"email": email, "password": new_password})["data"]["login"]


def test_fifth_wrong_otp_is_persisted_and_disables_request(
    browser: tuple[TestClient, TestMailbox], account_connection: Connection
) -> None:
    client, mailbox = browser
    email = "invalid-otp@example.test"
    register_account(client, email, "Initial-pass-long")
    execute(client, SEND, {"email": email})
    code = mailbox.codes[0][1]
    wrong = "000000" if code != "000000" else "000001"
    for attempts in range(1, 6):
        result = execute(client, VERIFY, {"email": email, "otp": wrong})
        assert result["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "OTP_INVALID"
        request = account_connection.execute(
            select(PasswordReset.failed_attempts, PasswordReset.invalidated_at)
        ).one()
        assert request.failed_attempts == attempts
    assert request.invalidated_at is not None
    assert "errors" in execute(client, VERIFY, {"email": email, "otp": code})


def test_resend_revokes_grant_and_applies_same_quota_to_unknown_email(
    browser: tuple[TestClient, TestMailbox],
) -> None:
    client, mailbox = browser
    email = "resend@example.test"
    register_account(client, email, "Initial-pass-long")
    known = execute(client, SEND, {"email": email})["data"]["requestPasswordReset"]
    unknown = execute(client, SEND, {"email": "unknown@example.test"})["data"][
        "requestPasswordReset"
    ]
    assert known == unknown
    assert len(mailbox.codes) == 1
    grant = execute(client, VERIFY, {"email": email, "otp": mailbox.codes[0][1]})["data"][
        "verifyPasswordResetOtp"
    ]["resetToken"]
    assert execute(client, RESEND, {"email": email})["data"]["resendResetOtp"]["accepted"]
    result = execute(
        client,
        RESET,
        {
            "resetToken": grant,
            "newPassword": "Newpass-long-value",
            "confirmPassword": "Newpass-long-value",
        },
    )
    assert result["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    denied = execute(client, RESEND, {"email": "another-unknown@example.test"})
    extensions = denied["errors"][0]["extensions"]
    assert extensions["code"] == "RATE_LIMITED"
    assert 0 < extensions["retryAfterSeconds"] <= 3600


def test_expired_code_and_mail_failure_are_handled(
    browser: tuple[TestClient, TestMailbox], caplog: pytest.LogCaptureFixture
) -> None:
    client, mailbox = browser
    email = "mail-failure@example.test"
    register_account(client, email, "Initial-pass-long")
    now = datetime.now(UTC)
    app.state.graphql_clock = FixedClock(now)
    execute(client, SEND, {"email": email})
    code = mailbox.codes[0][1]
    app.state.graphql_clock = FixedClock(now + timedelta(minutes=10))
    assert "errors" in execute(client, VERIFY, {"email": email, "otp": code})
    mailbox.offline = True
    payload = execute(client, RESEND, {"email": email})["data"]["resendResetOtp"]
    assert payload["accepted"]
    assert "Recovery email delivery failed" in caplog.text
    assert email not in caplog.text and code not in caplog.text


def test_expired_reset_grant_is_rejected(
    browser: tuple[TestClient, TestMailbox],
    account_connection: Connection,
) -> None:
    client, mailbox = browser
    email = "expired-grant@example.test"
    password = "Aa" + secrets.token_urlsafe(12)
    register_account(client, email, password)
    execute(client, SEND, {"email": email})
    grant = execute(client, VERIFY, {"email": email, "otp": mailbox.codes[-1][1]})["data"][
        "verifyPasswordResetOtp"
    ]["resetToken"]
    with Session(bind=account_connection, join_transaction_mode="create_savepoint") as session:
        row = session.scalar(select(PasswordReset))
        assert row is not None
        row.reset_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    new_password = "Bb" + secrets.token_urlsafe(12)
    error = execute(
        client,
        RESET,
        {
            "resetToken": grant,
            "newPassword": new_password,
            "confirmPassword": new_password,
        },
    )["errors"][0]
    assert error["extensions"]["code"] == "UNAUTHENTICATED"


def test_recovery_worker_removes_only_expired_records(
    browser: tuple[TestClient, TestMailbox],
    account_connection: Connection,
) -> None:
    client, _ = browser
    account = register_account(client, "cleanup@example.test", "Initial-pass-long")
    execute(client, SEND, {"email": "cleanup@example.test"})
    now = datetime.now(UTC) + timedelta(minutes=11)
    with Session(bind=account_connection, join_transaction_mode="create_savepoint") as session:
        reset = session.scalar(select(PasswordReset))
        refresh = session.scalar(select(RefreshSession))
        assert reset is not None and refresh is not None
        assert reset.otp_expires_at < now
        maintenance = IdentityMaintenance(session)
        assert maintenance.purge_expired_reset_requests(now) == 1
        assert maintenance.purge_expired_revocations(now) == 0
    assert execute(client, REFRESH, account["refreshToken"])["data"]["refreshSession"]
