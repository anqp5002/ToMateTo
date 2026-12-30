"""Integration tests for Identity internal HTTP API and outbox events."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.events import Event
from tomateto.services.identity import graphql_parts
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository
from tomateto.services.identity.events import IdentityEvents
from tomateto.services.identity.internal_api import get_identity_service
from tomateto.services.identity.internal_api import router as identity_internal_router

pytest_plugins = ["db.testing"]

CONTRACTS_DIR = Path(__file__).resolve().parents[4] / "contracts"


def _make_client(
    session: Session,
    identity_config: IdentityConfig,
    clock: FixedClock,
) -> tuple[TestClient, SessionTokenService]:
    tokens = SessionTokenService(identity_config, clock)
    service = IdentityService(
        AccountRepository(session),
        SessionRepository(session),
        tokens,
    )
    app = FastAPI()
    app.include_router(identity_internal_router)
    app.dependency_overrides[get_identity_service] = lambda: service
    return TestClient(app), tokens


def test_graphql_parts_register_the_account_operations() -> None:
    assert {part.__name__ for part in graphql_parts.QUERY} == {"AuthQuery", "ProfileQuery"}
    assert {part.__name__ for part in graphql_parts.MUTATION} == {
        "AuthMutation",
        "ProfileMutation",
        "RecoveryMutation",
    }


def test_internal_auth_verify_valid_and_invalid_tokens(
    session: Session,
    identity_config: IdentityConfig,
    clock: FixedClock,
) -> None:
    client, tokens = _make_client(session, identity_config, clock)
    user = AccountRepository(session).find_by_id(1)
    assert user is not None

    issued = tokens.issue(user)
    sample = json.loads((CONTRACTS_DIR / "internal" / "post_internal_auth_verify.json").read_text())

    # Valid token (no x-principal header required).
    ok_resp = client.post("/internal/auth/verify", json={"token": issued.raw})
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert set(body) == set(sample)
    assert body == {
        "userId": str(user.id),
        "jti": str(issued.jti),
        "version": user.token_version,
    }

    # Invalid token.
    bad_resp = client.post("/internal/auth/verify", json={"token": "invalid.jwt.token"})
    assert bad_resp.status_code == 401
    assert bad_resp.json() == {"code": "UNAUTHENTICATED"}

    # Revoked token.
    SessionRepository(session).revoke(issued.jti, user.id, issued.expires_at)
    revoked_resp = client.post("/internal/auth/verify", json={"token": issued.raw})
    assert revoked_resp.status_code == 401
    assert revoked_resp.json() == {"code": "UNAUTHENTICATED"}


def test_internal_auth_verify_rejects_version_mismatch_and_inactive(
    session: Session,
    identity_config: IdentityConfig,
    clock: FixedClock,
) -> None:
    client, tokens = _make_client(session, identity_config, clock)
    accounts = AccountRepository(session)
    user = accounts.find_by_id(2)
    assert user is not None
    issued = tokens.issue(user)

    accounts.bump_token_version(user.id)
    version_resp = client.post("/internal/auth/verify", json={"token": issued.raw})
    assert version_resp.status_code == 401
    assert version_resp.json() == {"code": "UNAUTHENTICATED"}

    # Re-issue at new version, then deactivate user.
    refreshed_user = accounts.find_by_id(user.id)
    assert refreshed_user is not None
    reissued = tokens.issue(refreshed_user)
    refreshed_user.is_active = False
    accounts.save(refreshed_user)

    inactive_resp = client.post("/internal/auth/verify", json={"token": reissued.raw})
    assert inactive_resp.status_code == 401
    assert inactive_resp.json() == {"code": "UNAUTHENTICATED"}


@pytest.mark.parametrize(
    ("event_type", "publish_fn"),
    [
        (
            "UserRegistered",
            lambda s: IdentityEvents.publish_user_registered(s, user_id=12, display_name="An"),
        ),
        (
            "UserProfileUpdated",
            lambda s: IdentityEvents.publish_user_profile_updated(
                s,
                user_id=12,
                display_name="An",
                avatar_media_id="22222222-2222-4222-8222-000000000001",
                cover_media_id=None,
                avatar_url="/media/22222222-2222-4222-8222-000000000001",
                public_profile_fields=["displayName", "avatarUrl"],
            ),
        ),
        (
            "UserDeactivated",
            lambda s: IdentityEvents.publish_user_deactivated(s, user_id=12),
        ),
    ],
)
def test_identity_outbox_events_match_json_schema(
    session: Session,
    event_type: str,
    publish_fn: Any,
) -> None:
    published: Event = publish_fn(session)

    row = (
        session.execute(
            text(
                "SELECT id, type, version, occurred_at, producer, data "
                "FROM outbox WHERE id = :id"
            ),
            {"id": published.id},
        )
        .mappings()
        .one()
    )

    envelope = Event(
        id=UUID(str(row["id"])),
        type=str(row["type"]),
        version=int(row["version"]),
        occurred_at=row["occurred_at"],
        producer=str(row["producer"]),
        data=dict(row["data"]),
    ).to_dict()

    schema = json.loads(
        (CONTRACTS_DIR / "events" / "schema" / f"{event_type}.v1.schema.json").read_text()
    )
    jsonschema.validate(
        instance=envelope,
        schema=schema,
        format_checker=jsonschema.FormatChecker(),
    )
