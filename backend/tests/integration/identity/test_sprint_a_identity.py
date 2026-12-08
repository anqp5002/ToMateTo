"""Run Identity on its own using PostgreSQL and a fake media provider."""

import secrets
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from tests.integration.identity.test_s9_auth_http import (
    REGISTER,
    VERIFY_REGISTRATION,
    RegistrationMailbox,
    execute,
    registration_input,
)
from tomateto._stubs.clock import Clock
from tomateto._stubs.errors import IntegrationError
from tomateto.services.identity.app import create_app
from tomateto.services.identity.business.profile_service import (
    ConsumedMedia,
    MediaPurpose,
    ProfileService,
)
from tomateto.services.identity.events import outbox, publish


class FakeMedia:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, MediaPurpose]] = []

    def consume(self, upload_id: str, owner_id: int, purpose: MediaPurpose) -> ConsumedMedia:
        self.calls.append((upload_id, owner_id, purpose))
        if upload_id == "unavailable":
            raise IntegrationError("Dịch vụ ảnh chưa khả dụng.")
        asset = uuid4()
        return ConsumedMedia(asset, f"/media/{asset}")


@pytest.fixture
def identity(
    monkeypatch: pytest.MonkeyPatch, db_connection: Connection, database_url: str
) -> Iterator[tuple[TestClient, RegistrationMailbox, FakeMedia]]:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("OTP_PEPPER", secrets.token_urlsafe(32))
    db_connection.execute(text("CREATE SCHEMA IF NOT EXISTS identity"))
    outbox.create(db_connection, checkfirst=True)
    application = create_app()
    mailbox, media = RegistrationMailbox(), FakeMedia()
    with TestClient(application) as client:
        application.state.graphql_session_factory = lambda: Session(
            bind=db_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        application.state.recovery_email = mailbox
        application.state.identity_media = media
        yield client, mailbox, media


def _register(client: TestClient, mailbox: RegistrationMailbox) -> str:
    email = "identity-a@example.test"
    data = execute(client, REGISTER, registration_input(email, "Aa" + secrets.token_urlsafe(16)))
    ticket = data["data"]["register"]["registrationToken"]
    result = execute(
        client,
        VERIFY_REGISTRATION,
        {
            "email": email,
            "otp": mailbox.registration_codes[email],
            "registrationToken": ticket,
        },
    )
    token: str = result["data"]["verifyRegistration"]["accessToken"]
    return token


def test_router_verification_and_outbox(
    identity: tuple[TestClient, RegistrationMailbox, FakeMedia],
    db_connection: Connection,
) -> None:
    client, mailbox, _ = identity
    token = _register(client, mailbox)
    response = client.post("/internal/auth/verify", json={"token": token})
    assert response.status_code == 200
    principal = response.json()
    assert set(principal) == {"userId", "jti", "version"}
    assert (
        client.post("/internal/auth/verify", json={"token": secrets.token_urlsafe(32)}).status_code
        == 401
    )
    events = [tuple(row) for row in db_connection.execute(select(outbox.c.type, outbox.c.data))]
    assert events == [("UserRegistered", {"userId": principal["userId"], "displayName": "Minh"})]

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as session:
        profiles = ProfileService(session, Clock(), publish)
        profiles.deactivate(int(principal["userId"]))
        profiles.deactivate(int(principal["userId"]))
    assert client.post("/internal/auth/verify", json={"token": token}).status_code == 401
    deleted = (
        db_connection.execute(select(outbox.c.data).where(outbox.c.type == "UserDeactivated"))
        .scalars()
        .all()
    )
    assert deleted == [{"userId": principal["userId"]}]


def test_profile_visibility_media_and_rollback(
    identity: tuple[TestClient, RegistrationMailbox, FakeMedia],
    db_connection: Connection,
) -> None:
    client, mailbox, media = identity
    token = _register(client, mailbox)
    update = """
      mutation($input: UpdateProfileInput!) {
        updateProfile(input: $input) { id displayName bio avatarUrl visibleFields }
      }
    """
    assert (
        execute(client, update, {"displayName": "Khách"})["errors"][0]["extensions"]["code"]
        == "UNAUTHENTICATED"
    )
    updated = execute(
        client,
        update,
        {"displayName": "Tên mới", "bio": "Riêng tư", "avatarUploadId": "u1"},
        token,
    )["data"]["updateProfile"]
    assert updated["displayName"] == "Tên mới"
    assert updated["avatarUrl"].startswith("/media/")
    assert media.calls == [("u1", int(updated["id"]), "AVATAR")]
    rejected = execute(
        client, update, {"displayName": "Không lưu", "avatarUploadId": "unavailable"}, token
    )
    assert rejected["errors"][0]["extensions"]["code"] == "INTEGRATION_UNAVAILABLE"
    visibility = (
        "mutation($input: [String!]!) { setProfileVisibility(fields: $input) { visibleFields } }"
    )
    result = client.post(
        "/graphql",
        json={"query": visibility, "variables": {"input": ["displayName"]}},
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert result["data"]["setProfileVisibility"]["visibleFields"] == ["displayName"]
    forbidden = client.post(
        "/graphql",
        json={"query": visibility, "variables": {"input": ["email"]}},
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert forbidden["errors"][0]["extensions"]["code"] == "VALIDATION_FAILED"
    events = (
        db_connection.execute(select(outbox.c.data).where(outbox.c.type == "UserProfileUpdated"))
        .scalars()
        .all()
    )
    assert sorted(item["displayName"] or "" for item in events) == ["", "Tên mới"]
    assert all("email" not in item and "bio" not in item for item in events)
