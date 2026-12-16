"""#75: preserve Identity state on a new install and on a live schema upgrade."""

import secrets
from typing import Any, cast
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from alembic import command
from db.scripts.migrate_public_to_schemas import migrate_identity
from fastapi.testclient import TestClient
from sqlalchemy import Engine, inspect, text

from tests.integration.identity.test_edge_and_identity_b import _FakeRedis
from tests.integration.platform.test_schema_isolation_b import (
    _prepare_roles_and_extensions,
    _seed_public_and_upgrade,
    _service_alembic_config,
)
from tomateto.edge.app import EdgeConfig, create_edge_app
from tomateto.edge.auth_cache import RedisClientProtocol, RedisEdgeAuthCache
from tomateto.service_kit.db import session_factory
from tomateto.services.identity.app import create_identity_app
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.password_policy import PasswordPolicy
from tomateto.services.identity.redis_auth_cache import RedisIdentityAuthCache

TABLES = ("pending_registrations", "refresh_sessions")


def test_upgrade_keeps_existing_identity_users(isolated_sb_engine: Engine) -> None:
    engine = isolated_sb_engine
    _prepare_roles_and_extensions(engine)
    config = _service_alembic_config(
        "identity", db_url=engine.url.render_as_string(hide_password=False)
    )
    command.upgrade(config, "0001_identity_schema")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO identity.users(email,email_normalized,display_name,password_hash) "
                "VALUES ('old@example.org','old@example.org','Old','fixture')"
            )
        )
    command.upgrade(config, "head")
    fk = inspect(engine).get_foreign_keys("refresh_sessions", schema="identity")
    assert len(fk) == 1
    assert fk[0]["referred_schema"] == "identity"
    assert fk[0]["referred_table"] == "users"
    assert fk[0]["options"]["ondelete"] == "CASCADE"
    with engine.begin() as conn:
        assert migrate_identity(conn)["refresh_sessions"] == 0
    command.downgrade(config, "0001_identity_schema")
    assert not set(TABLES).intersection(inspect(engine).get_table_names(schema="identity"))
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT display_name FROM identity.users")) == "Old"


def test_schema_matches_0003_and_copy_is_repeatable(isolated_sb_engine: Engine) -> None:
    engine = isolated_sb_engine
    _seed_public_and_upgrade(engine)
    inspector = inspect(engine)
    for table in TABLES:

        def signature(schema: str, name: str = table) -> tuple[Any, ...]:
            return (
                [
                    (c["name"], str(c["type"]), c["nullable"])
                    for c in inspector.get_columns(name, schema)
                ],
                inspector.get_pk_constraint(name, schema)["constrained_columns"],
                {idx["name"]: idx["column_names"] for idx in inspector.get_indexes(name, schema)},
            )

        assert signature("identity") == signature("public")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO public.pending_registrations VALUES "
                "('p@example.org','p@example.org','Pending','pending','hash','otp','request',now(),2)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.refresh_sessions VALUES "
                "('old',:sid,10,0,now(),now(),now(),now()),('new',:sid,10,0,now(),now(),NULL,NULL)"
            ),
            {"sid": uuid4()},
        )
        first = migrate_identity(conn)
        assert first["refresh_sessions"] == 2 and first["pending_registrations"] == 1
        assert migrate_identity(conn) == first
        for name in TABLES:
            assert (
                conn.execute(
                    text(
                        f"SELECT * FROM public.{name} EXCEPT ALL SELECT * FROM identity.{name}"  # noqa: S608
                    )
                ).all()
                == []
            )


def test_registration_survives_migration_and_rotated_token_logs_out(
    isolated_sb_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = isolated_sb_engine
    _seed_public_and_upgrade(engine)
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    key = secrets.token_bytes(32)
    config = IdentityConfig(jwt_secret=secrets.token_hex(32), otp_pepper=secrets.token_hex(32))
    mail = Mock()
    email = "pending@example.org"
    password = "Mixed" + secrets.token_hex(12)
    # Begin on the shared database, then finish OTP verification on the standalone app.
    previous = create_identity_app(
        session_factory_fn=session_factory(engine), identity_config=config
    )
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE public.users SET password_hash=:digest WHERE id=10"),
            {"digest": PasswordPolicy().hash(password)},
        )
    with TestClient(previous) as old:
        existing = old.post(
            "/graphql",
            json={
                "query": "mutation($v:LoginInput!){login(input:$v){refreshToken}}",
                "variables": {"v": {"email": "u10@example.invalid", "password": password}},
            },
        ).json()["data"]["login"]["refreshToken"]
        previous.state.recovery_email = mail
        result = old.post(
            "/graphql",
            json={
                "query": "mutation($v:RegisterInput!){register(input:$v){registrationToken}}",
                "variables": {
                    "v": {
                        "email": email,
                        "displayName": "Minh",
                        "username": "minh75",
                        "password": password,
                        "confirmPassword": password,
                    }
                },
            },
        ).json()
        assert not result.get("errors")
        ticket = result["data"]["register"]["registrationToken"]
        otp = mail.send_registration_code.call_args.args[1]
    with engine.begin() as conn:
        assert migrate_identity(conn)["pending_registrations"] == 1

    redis = cast(RedisClientProtocol, _FakeRedis())
    identity = create_identity_app(
        identity_config=config, internal_principal_key=key, auth_cache=RedisIdentityAuthCache(redis)
    )
    edge = create_edge_app(
        config=EdgeConfig(signing_key=key, jwt_secret=config.jwt_secret),
        auth_cache=RedisEdgeAuthCache(redis),
        identity_transport=httpx.ASGITransport(app=identity),
        router_transport=httpx.ASGITransport(app=identity),
    )
    with TestClient(identity), TestClient(edge) as client:
        identity.state.recovery_email = mail

        def gql(query: str, variables: dict[str, Any], token: str | None = None) -> Any:
            headers = {"Authorization": "Bearer " + token} if token else {}
            return client.post(
                "/graphql", json={"query": query, "variables": variables}, headers=headers
            ).json()

        verified = gql(
            "mutation($v:VerifyRegistrationInput!){verifyRegistration(input:$v)"
            "{accessToken refreshToken user{id}}}",
            {"v": {"email": email, "otp": otp, "registrationToken": ticket}},
        )
        assert not verified.get("errors")
        auth = verified["data"]["verifyRegistration"]
        viewer = "{viewer{id}}"
        assert gql(viewer, {}, auth["accessToken"])["data"]["viewer"] == auth["user"]
        refresh = "mutation($t:String!){refreshSession(refreshToken:$t){accessToken refreshToken}}"
        carried = gql(refresh, {"t": existing})["data"]["refreshSession"]
        assert gql(viewer, {}, carried["accessToken"])["data"]["viewer"]["id"] == "10"
        # Reusing an already rotated token must also invalidate the cached session.
        assert gql(refresh, {"t": existing})["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        replay = gql(viewer, {}, carried["accessToken"])
        assert replay["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        rotated = gql(refresh, {"t": auth["refreshToken"]})["data"]["refreshSession"]
        assert rotated["refreshToken"] != auth["refreshToken"]
        assert gql(viewer, {}, rotated["accessToken"])["data"]["viewer"] == auth["user"]
        logout = "mutation($t:String!){logout(refreshToken:$t){success}}"
        assert gql(logout, {"t": rotated["refreshToken"]})["data"]["logout"]["success"]
        for denied in (
            gql(viewer, {}, rotated["accessToken"]),
            gql(refresh, {"t": rotated["refreshToken"]}),
        ):
            assert denied["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM identity.pending_registrations")) == 0
        assert conn.scalar(text("SELECT count(*) FROM public.pending_registrations")) == 1
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM identity.refresh_sessions "
                    "WHERE user_id <> 10 AND revoked_at IS NOT NULL"
                )
            )
            == 2
        )
