import secrets
from collections.abc import Iterator
from hashlib import sha256
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from tomateto.main import app
from tomateto.services.identity.domain.user import User
from tomateto.services.identity.events import IdentityEvents

pytest_plugins = ["db.testing"]

REGISTER = (
    "mutation($input: RegisterInput!) { register(input: $input)" " { accepted registrationToken } }"
)
VERIFY_REGISTRATION = (
    "mutation($input: VerifyRegistrationInput!) { verifyRegistration(input: $input)"
    " { accessToken expiresInSeconds refreshToken refreshExpiresInSeconds"
    " user { id displayName } } }"
)
LOGIN = "mutation($input: LoginInput!) { login(input: $input) { accessToken refreshToken } }"
REFRESH = (
    "mutation($input: String!) { refreshSession(refreshToken: $input)"
    " { accessToken refreshToken } }"
)
LOGOUT = "mutation { logout { success } }"
USERNAME_AVAILABLE = "query($input: String!) { registrationUsernameAvailable(username: $input) }"


def execute(
    client: TestClient,
    query: str,
    input: dict[str, str] | list[str] | str | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    response = client.post(
        "/graphql",
        json={"query": query, "variables": {"input": input}},
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


class RegistrationMailbox:
    def __init__(self) -> None:
        self.registration_codes: dict[str, str] = {}

    def send_registration_code(self, email: str, code: str) -> None:
        self.registration_codes[email] = code


def verify_registration(client: TestClient, email: str, ticket: str) -> dict[str, Any]:
    code = app.state.recovery_email.registration_codes[email]
    return execute(
        client, VERIFY_REGISTRATION, {"email": email, "otp": code, "registrationToken": ticket}
    )


def registration_input(email: str, password: str) -> dict[str, str]:
    return {
        "email": email,
        "username": "user_" + sha256(email.lower().encode()).hexdigest()[:12],
        "password": password,
        "confirmPassword": password,
        "displayName": "Minh",
    }


def register_account(client: TestClient, email: str, password: str) -> dict[str, Any]:
    start = execute(client, REGISTER, registration_input(email, password))["data"]["register"]
    result = verify_registration(client, email, start["registrationToken"])
    return cast(dict[str, Any], result["data"]["verifyRegistration"])


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, account_connection: Connection) -> Iterator[TestClient]:
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("OTP_PEPPER", secrets.token_urlsafe(32))
    with TestClient(app) as browser:
        # Same wiring as content/platform tests: a fresh Session per request,
        # bound to the test transaction, never the test's own session.
        app.state.graphql_session_factory = lambda: Session(
            bind=account_connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        app.state.recovery_email = RegistrationMailbox()
        yield browser


def test_auth_lifecycle(client: TestClient, account_connection: Connection) -> None:
    email = "User@example.test"
    password = "MiNh42"  # noqa: S105 - six-character fixture for the minimum boundary
    credentials = {"email": email, "password": password}
    registration = {**registration_input(email, password), "username": "Minh_2026"}
    start = execute(client, REGISTER, registration)["data"]["register"]
    assert start["accepted"] and set(start) == {"accepted", "registrationToken"}
    assert (
        account_connection.scalar(select(User.id).where(User.email_normalized == email.lower()))
        is None
    )
    assert "errors" in execute(client, LOGIN, credentials)
    result = verify_registration(client, email, start["registrationToken"])["data"][
        "verifyRegistration"
    ]
    account_id = int(result["user"]["id"])
    assert result["user"]["displayName"] == "Minh"
    assert account_connection.execute(
        select(User.username, User.username_normalized).where(User.id == account_id)
    ).one() == ("Minh_2026", "minh_2026")
    public_fields = account_connection.scalar(
        select(User.public_profile_fields).where(User.id == account_id)
    )
    assert public_fields == ["displayName", "avatarUrl", "bio"]
    assert account_connection.scalar(select(User.public_profile_fields).where(User.id == 1)) == []
    assert result["expiresInSeconds"] == 900
    assert result["refreshExpiresInSeconds"] == 1209600
    event = account_connection.execute(
        text("SELECT data FROM outbox WHERE type = 'UserRegistered' AND data->>'userId' = :id"),
        {"id": str(account_id)},
    ).scalar_one()
    assert event == {"userId": str(account_id), "displayName": "Minh"}
    duplicate = execute(
        client, REGISTER, {**registration, "email": email.lower(), "username": "Free_Username"}
    )
    assert duplicate["data"]["register"]["accepted"]
    assert set(duplicate["data"]["register"]) == set(start)
    assert verify_registration(client, email, start["registrationToken"])["errors"]
    invalid = execute(client, REGISTER, {**registration, "password": ""})
    assert invalid["errors"][0]["extensions"]["fieldErrors"][0]["field"] == "password"
    unknown = execute(client, LOGIN, {**credentials, "email": "missing@example.test"})
    wrong = execute(client, LOGIN, {**credentials, "password": secrets.token_urlsafe(12)})
    assert unknown["errors"][0]["message"] == wrong["errors"][0]["message"]
    assert wrong["errors"][0]["extensions"]["detailCode"] == "LOGIN_FAILED"
    token = execute(client, LOGIN, {**credentials, "email": "MiNh_2026"})["data"]["login"][
        "accessToken"
    ]
    assert execute(client, "{ viewer { id } }", token=token)["data"]["viewer"]["id"] == str(
        account_id
    )
    content_query = '{ post(id: "0") { id } }'
    assert (
        execute(client, content_query, token=token)["errors"][0]["extensions"]["code"]
        == "VALIDATION_FAILED"
    )
    assert execute(client, LOGOUT, token=token)["data"]["logout"]["success"]
    assert (
        execute(client, LOGOUT, token=token)["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    )
    assert (
        execute(client, "{ viewer { id } }", token=token)["errors"][0]["extensions"]["code"]
        == "UNAUTHENTICATED"
    )

    assert (
        execute(client, content_query, token=token)["errors"][0]["extensions"]["code"]
        == "UNAUTHENTICATED"
    )


def test_outbox_failure_rolls_back_account(
    client: TestClient, account_connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(session: Session, *, user_id: int, display_name: str) -> None:
        raise RuntimeError("Outbox unavailable")

    monkeypatch.setattr(IdentityEvents, "publish_user_registered", staticmethod(fail))
    email = "rollback@example.test"
    start = execute(
        client,
        REGISTER,
        registration_input(email, "Aa" + secrets.token_urlsafe(12)),
    )["data"]["register"]
    result = verify_registration(client, email, start["registrationToken"])
    assert result.get("errors")
    assert (
        account_connection.execute(
            select(User.id).where(User.email_normalized == email)
        ).scalar_one_or_none()
        is None
    )


def test_refresh_rotation_revokes_the_family_on_reuse(client: TestClient) -> None:
    auth = register_account(client, "rotation@example.test", "Aa" + secrets.token_urlsafe(16))
    refresh = auth["refreshToken"]
    rotated = execute(client, REFRESH, refresh)["data"]["refreshSession"]
    assert rotated["refreshToken"] != refresh
    assert execute(client, "{ viewer { id } }", token=rotated["accessToken"])["data"]["viewer"]
    assert execute(client, REFRESH, refresh)["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    assert execute(client, REFRESH, rotated["refreshToken"])["errors"]
    assert execute(client, "{ viewer { id } }", token=rotated["accessToken"])["errors"]


def test_login_throttles_unknown_and_known_accounts_without_disclosing_them(
    client: TestClient,
) -> None:
    register_account(client, "known@example.test", "Aa" + secrets.token_urlsafe(16))
    for email in ("known@example.test", "unknown@example.test"):
        for _ in range(5):
            result = execute(client, LOGIN, {"email": email, "password": secrets.token_urlsafe(16)})
            assert result["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        result = execute(client, LOGIN, {"email": email, "password": secrets.token_urlsafe(16)})
        error = result["errors"][0]["extensions"]
        assert error["code"] == "RATE_LIMITED"
        assert 0 < error["retryAfterSeconds"] <= 300


def test_login_throttles_one_device_across_email_and_username(client: TestClient) -> None:
    email = "device-limit@example.test"
    password = "Aa" + secrets.token_urlsafe(16)
    register_account(client, email, password)
    username = registration_input(email, password)["username"]
    device = secrets.token_urlsafe(24)
    wrong = secrets.token_urlsafe(16)

    for identifier in (email, username, email.upper(), username.upper(), email):
        response = execute(
            client, LOGIN, {"email": identifier, "password": wrong, "deviceId": device}
        )
        assert response["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"

    for device_id, is_same in ((device, True), (secrets.token_urlsafe(24), False), ("", False)):
        response = execute(
            client, LOGIN, {"email": username, "password": password, "deviceId": device_id}
        )
        error = response["errors"][0]["extensions"]
        assert error["code"] == "RATE_LIMITED"
        delay = error["retryAfterSeconds"]
        assert (0 < delay <= 60) if is_same else (60 < delay <= 300)


def test_registration_blocks_common_password_and_locks_otp_after_five_misses(
    client: TestClient, account_connection: Connection
) -> None:
    email = "pending@example.test"
    rejected = execute(client, REGISTER, registration_input(email, "PasswordPassword"))
    assert rejected["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "PASSWORD_BLOCKED"
    accepted = execute(
        client,
        REGISTER,
        registration_input(email, "Aa" + secrets.token_urlsafe(16)),
    )["data"]["register"]
    code = app.state.recovery_email.registration_codes[email]
    wrong = "000000" if code != "000000" else "000001"
    for _ in range(5):
        result = execute(
            client,
            VERIFY_REGISTRATION,
            {
                "email": email,
                "otp": wrong,
                "registrationToken": accepted["registrationToken"],
            },
        )
        assert result["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "OTP_INVALID"
    assert verify_registration(client, email, accepted["registrationToken"])["errors"]
    assert account_connection.scalar(select(User.id).where(User.email_normalized == email)) is None


def test_registration_rejects_invalid_username_and_mismatched_confirmation(
    client: TestClient,
) -> None:
    email = "validate-form@example.test"
    fields = registration_input(email, "Aa" + secrets.token_urlsafe(16))
    for changes, field, code in (
        ({"username": "Minh Nguyen"}, "username", "USERNAME_INVALID"),
        ({"confirmPassword": secrets.token_urlsafe(16)}, "confirmPassword", "PASSWORD_MISMATCH"),
        ({"email": "missing-at-sign"}, "email", "EMAIL_INVALID"),
    ):
        response = execute(client, REGISTER, {**fields, **changes})
        error = response["errors"][0]["extensions"]["fieldErrors"][0]
        assert (error["field"], error["code"]) == (field, code)
    assert not app.state.recovery_email.registration_codes


def test_registration_checks_password_length_and_case(client: TestClient) -> None:
    email = "invalid-password@example.test"
    for password, expected in (
        ("MiNh4", "PASSWORD_INVALID"),
        ("minh42", "PASSWORD_CASE_REQUIRED"),
        ("MINH42", "PASSWORD_CASE_REQUIRED"),
    ):
        response = execute(client, REGISTER, registration_input(email, password))
        error = response["errors"][0]["extensions"]["fieldErrors"][0]
        assert (error["field"], error["code"]) == ("password", expected)
    assert not app.state.recovery_email.registration_codes


def test_taken_username_is_reported_before_sending_otp(client: TestClient) -> None:
    first = "one@example.test"
    second = "two@example.test"
    password = "Aa" + secrets.token_urlsafe(16)
    register_account(client, first, password)
    fields = {
        **registration_input(second, password),
        "username": registration_input(first, password)["username"].upper(),
    }
    result = execute(client, REGISTER, fields)
    error = result["errors"][0]["extensions"]["fieldErrors"][0]
    assert (error["field"], error["code"]) == ("username", "USERNAME_EXISTS")
    assert second not in app.state.recovery_email.registration_codes
    accepted = execute(client, REGISTER, {**fields, "username": "Different_Name"})
    assert accepted["data"]["register"]["accepted"]
    assert second in app.state.recovery_email.registration_codes


def test_live_username_check_only_returns_availability_and_sends_no_otp(
    client: TestClient,
) -> None:
    email = "availability@example.test"
    password = "Aa" + secrets.token_urlsafe(16)
    register_account(client, email, password)
    username = registration_input(email, password)["username"]
    sent = dict(app.state.recovery_email.registration_codes)
    unauthorized = execute(
        client, USERNAME_AVAILABLE, username.upper(), token=secrets.token_urlsafe(16)
    )
    assert unauthorized["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    taken = execute(client, USERNAME_AVAILABLE, username.upper())
    assert taken == {"data": {"registrationUsernameAvailable": False}}
    free = execute(client, USERNAME_AVAILABLE, "   Another_Name   ")
    assert free == {"data": {"registrationUsernameAvailable": True}}
    invalid = execute(client, USERNAME_AVAILABLE, "name@invalid")
    assert invalid["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "USERNAME_INVALID"
    assert app.state.recovery_email.registration_codes == sent


def test_username_taken_while_waiting_for_otp_is_reported_at_verification(
    client: TestClient,
) -> None:
    first = "one@example.test"
    second = "two@example.test"
    password = "Aa" + secrets.token_urlsafe(16)
    username = registration_input(first, password)["username"]
    fields = {**registration_input(second, password), "username": username.upper()}
    pending = execute(client, REGISTER, fields)["data"]["register"]
    register_account(client, first, password)
    result = verify_registration(client, second, pending["registrationToken"])
    error = result["errors"][0]["extensions"]["fieldErrors"][0]
    assert (error["field"], error["code"]) == ("username", "USERNAME_EXISTS")
