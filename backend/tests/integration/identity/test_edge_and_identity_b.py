"""Sprint B integration tests for Edge Proxy, Identity Federation, Redis Auth Cache, and Workers."""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from graphql import parse
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from tomateto.edge.app import EdgeConfig, create_edge_app
from tomateto.edge.auth_cache import (
    CacheStatus,
    InMemoryEdgeAuthCache,
    RedisClientProtocol,
    RedisEdgeAuthCache,
)
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.job_lock import JobLock
from tomateto.service_kit.principal import TEST_KEY, Principal, sign_for_test, verify
from tomateto.services.identity.app import create_identity_app
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.domain.user import User
from tomateto.services.identity.federation import (
    PublicUserRecord,
    SqlPublicUserBatchReader,
    export_sdl,
)
from tomateto.services.identity.redis_auth_cache import (
    InMemoryIdentityAuthCache,
    RedisIdentityAuthCache,
    WriteThroughAuthFacade,
)
from tomateto.services.identity.worker import (
    PURGE_RESET_REQUESTS_JOB,
    PURGE_REVOCATIONS_JOB,
    purge_expired_reset_requests,
    purge_expired_revocations,
)
from tomateto.services.identity.worker import main as worker_main


class _FakeRedis:
    """Minimal thread-unsafe in-memory Redis double supporting TTL keys."""

    def __init__(self, *, fail_on_op: bool = False) -> None:
        self.store: dict[str, tuple[str, int | None]] = {}
        self.fail_on_op = fail_on_op

    def get(self, name: str) -> str | None:
        if self.fail_on_op:
            raise RedisError("redis down")
        entry = self.store.get(name)
        return entry[0] if entry is not None else None

    def set(self, name: str, value: str, *, ex: int | None = None) -> bool:
        if self.fail_on_op:
            raise RedisError("redis down")
        self.store[name] = (value, ex)
        return True

    def delete(self, *names: str) -> int:
        if self.fail_on_op:
            raise RedisError("redis down")
        removed = 0
        for name in names:
            if name in self.store:
                del self.store[name]
                removed += 1
        return removed


class _FakeAccounts:
    def __init__(self, users: dict[int, User]) -> None:
        self.users = users

    def find_by_id(self, user_id: int, for_update: bool = False) -> User | None:
        _ = for_update
        return self.users.get(user_id)


class _FakeSessions:
    def __init__(self) -> None:
        self.revoked: set[UUID] = set()

    def is_revoked(self, jti: UUID) -> bool:
        return jti in self.revoked

    def revoke(self, jti: UUID, user_id: int, expires_at: datetime) -> None:
        _ = (user_id, expires_at)
        self.revoked.add(jti)


class _RecordingBatchReader:
    def __init__(self, records: dict[int, PublicUserRecord]) -> None:
        self._records = records
        self.calls: list[list[int]] = []

    def batch_get(self, user_ids: Sequence[int]) -> Mapping[int, PublicUserRecord]:
        batch = list(user_ids)
        self.calls.append(batch)
        return {uid: self._records[uid] for uid in batch if uid in self._records}


class _CountingVerifyTransport(httpx.AsyncBaseTransport):
    """Wrap an ASGI transport and count calls to `/internal/auth/verify`."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self.verify_calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/auth/verify":
            self.verify_calls += 1
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _make_user(
    user_id: int,
    *,
    display_name: str = "User",
    token_version: int = 1,
    is_active: bool = True,
    avatar_media_id: UUID | None = None,
    public_profile_fields: list[str] | None = None,
) -> User:
    return User(
        id=user_id,
        email=f"u{user_id}@example.invalid",
        email_normalized=f"u{user_id}@example.invalid",
        password_hash=secrets.token_hex(16),
        display_name=display_name,
        token_version=token_version,
        is_active=is_active,
        avatar_media_id=avatar_media_id,
        public_profile_fields=public_profile_fields or [],
    )


def _make_identity_fixture() -> (
    tuple[
        FastAPI,
        SessionTokenService,
        _FakeAccounts,
        _FakeSessions,
        _RecordingBatchReader,
        FixedClock,
    ]
):
    clock = FixedClock(datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
    config = IdentityConfig(
        jwt_secret=secrets.token_hex(32),
        otp_pepper=secrets.token_hex(16),
    )
    tokens = SessionTokenService(config, clock)
    avatar_1 = UUID("11111111-1111-4111-8111-000000000001")
    avatar_2 = UUID("22222222-2222-4222-8222-000000000002")
    users = {
        1: _make_user(
            1,
            display_name="An",
            token_version=2,
            avatar_media_id=avatar_1,
            public_profile_fields=["displayName", "avatarUrl"],
        ),
        2: _make_user(
            2,
            display_name="Bình",
            token_version=1,
            avatar_media_id=avatar_2,
            public_profile_fields=["displayName"],
        ),
        3: _make_user(
            3,
            display_name="Chi",
            token_version=0,
            avatar_media_id=avatar_2,
            public_profile_fields=[],
        ),
        4: _make_user(
            4,
            display_name="Ẩn",
            token_version=0,
            is_active=False,
            public_profile_fields=["displayName", "avatarUrl"],
        ),
    }
    accounts = _FakeAccounts(users)
    sessions = _FakeSessions()
    identity_service = IdentityService(accounts, sessions, tokens)
    records = {
        uid: PublicUserRecord(
            user_id=u.id,
            display_name=u.display_name,
            avatar_media_id=u.avatar_media_id,
            public_profile_fields=tuple(u.public_profile_fields),
            is_active=u.is_active,
        )
        for uid, u in users.items()
    }
    reader = _RecordingBatchReader(records)
    identity_app = create_identity_app(
        identity_service=identity_service,
        public_user_reader=reader,
        identity_config=config,
        internal_principal_key=TEST_KEY,
        clock=clock,
    )
    return identity_app, tokens, accounts, sessions, reader, clock


def _make_mock_content_app(captured: list[dict[str, Any]]) -> FastAPI:
    content_app = FastAPI()

    @content_app.post("/media/uploads")
    async def upload(request: Request) -> JSONResponse:
        body = await request.body()
        captured.append(
            {
                "method": "POST",
                "path": request.url.path,
                "x-principal": request.headers.get("x-principal"),
                "x-auth-error": request.headers.get("x-auth-error"),
                "x-request-id": request.headers.get("x-request-id"),
                "content-type": request.headers.get("content-type"),
                "body": body,
            }
        )
        return JSONResponse({"uploadId": "u1", "url": "/media/u1"}, status_code=201)

    @content_app.get("/media/{asset_id}")
    async def get_media(asset_id: str, request: Request) -> JSONResponse:
        captured.append(
            {
                "method": "GET",
                "path": request.url.path,
                "x-principal": request.headers.get("x-principal"),
                "x-auth-error": request.headers.get("x-auth-error"),
                "x-request-id": request.headers.get("x-request-id"),
            }
        )
        return JSONResponse({"assetId": asset_id, "ok": True}, status_code=200)

    return content_app


def _make_header_capturing_router(captured: list[dict[str, Any]]) -> FastAPI:
    router_app = FastAPI()

    @router_app.post("/graphql")
    async def graphql_sink(request: Request) -> JSONResponse:
        payload = await request.json()
        captured.append(
            {
                "x-principal": request.headers.get("x-principal"),
                "x-auth-error": request.headers.get("x-auth-error"),
                "x-request-id": request.headers.get("x-request-id"),
                "payload": payload,
            }
        )
        if request.headers.get("x-auth-error"):
            return JSONResponse(
                {
                    "data": None,
                    "errors": [
                        {
                            "message": "Phiên đã hết. Vui lòng đăng nhập lại.",
                            "extensions": {"code": request.headers["x-auth-error"]},
                        }
                    ],
                },
                status_code=200,
            )
        return JSONResponse({"data": {"ok": True}}, status_code=200)

    return router_app


def test_identity_app_health_verify_and_federation_batch_dataloader() -> None:
    """Identity app exposes `/health`, `/internal/auth/verify`, and batch `_entities` DataLoader."""
    identity_app, tokens, accounts, sessions, reader, _ = _make_identity_fixture()
    sdl = export_sdl()
    parse(sdl)
    assert 'type PublicUser @key(fields: "id")' in sdl
    assert "displayName: String" in sdl
    assert "avatarUrl: String" in sdl

    user1 = accounts.users[1]
    token = tokens.issue(user1)

    with TestClient(identity_app) as client:
        assert client.get("/health").json() == {"status": "ok"}

        # Valid token
        ok_resp = client.post("/internal/auth/verify", json={"token": token.raw})
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {
            "userId": "1",
            "jti": str(token.jti),
            "version": user1.token_version,
        }

        # Invalid token
        bad_resp = client.post("/internal/auth/verify", json={"token": "not.a.jwt"})
        assert bad_resp.status_code == 401
        assert bad_resp.json() == {"code": "UNAUTHENTICATED"}

        # Revoked token
        sessions.revoke(token.jti, user1.id, token.expires_at)
        rev_resp = client.post("/internal/auth/verify", json={"token": token.raw})
        assert rev_resp.status_code == 401
        assert rev_resp.json() == {"code": "UNAUTHENTICATED"}

        # Batch _entities query as guest -> 1 batch call for 4 IDs + allowlist enforced
        query = (
            "query($reps: [_Any!]!) { "
            "_entities(representations: $reps) { "
            "... on PublicUser { id displayName avatarUrl } "
            "} }"
        )
        reps = [
            {"__typename": "PublicUser", "id": "1"},
            {"__typename": "PublicUser", "id": "2"},
            {"__typename": "PublicUser", "id": "3"},
            {"__typename": "PublicUser", "id": "4"},
            {"__typename": "PublicUser", "id": "999"},
        ]
        guest_gql = client.post("/graphql", json={"query": query, "variables": {"reps": reps}})
        assert guest_gql.status_code == 200
        gql_body = guest_gql.json()
        assert gql_body.get("errors") is None
        assert gql_body["data"]["_entities"] == [
            {
                "id": "1",
                "displayName": "An",
                "avatarUrl": "/media/11111111-1111-4111-8111-000000000001",
            },
            {"id": "2", "displayName": "Bình", "avatarUrl": None},
            {"id": "3", "displayName": None, "avatarUrl": None},
            {"id": "4", "displayName": None, "avatarUrl": None},
            None,
        ]
        # DataLoader batched all 5 IDs in a single call (no N+1)
        assert reader.calls == [[1, 2, 3, 4, 999]]

        # Signed x-principal for user 3 (owner sees own hidden fields)
        owner_gql = client.post(
            "/graphql",
            json={"query": query, "variables": {"reps": [{"__typename": "PublicUser", "id": "3"}]}},
            headers={"x-principal": sign_for_test(3)},
        )
        assert owner_gql.status_code == 200
        assert owner_gql.json()["data"]["_entities"] == [
            {
                "id": "3",
                "displayName": "Chi",
                "avatarUrl": "/media/22222222-2222-4222-8222-000000000002",
            }
        ]

        # x-auth-error: UNAUTHENTICATED -> HTTP 200 with GraphQL UNAUTHENTICATED error
        err_gql = client.post(
            "/graphql",
            json={"query": "{ _service { sdl } }"},
            headers={"x-auth-error": "UNAUTHENTICATED"},
        )
        assert err_gql.status_code == 200
        assert err_gql.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"

        # Tampered x-principal -> HTTP 200 UNAUTHENTICATED
        tampered_gql = client.post(
            "/graphql",
            json={"query": "{ _service { sdl } }"},
            headers={"x-principal": "forged.signature"},
        )
        assert tampered_gql.status_code == 200
        assert tampered_gql.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"


def test_edge_proxy_strips_spoofed_headers_and_routes_graphql_and_media() -> None:
    """Edge strips spoofed headers, enforces GraphQL 200 vs Media 401, and caches verifies."""
    identity_app, tokens, accounts, _, reader, clock = _make_identity_fixture()
    counting_identity_transport = _CountingVerifyTransport(httpx.ASGITransport(app=identity_app))

    router_captured: list[dict[str, Any]] = []
    router_app = _make_header_capturing_router(router_captured)

    content_captured: list[dict[str, Any]] = []
    content_app = _make_mock_content_app(content_captured)

    fake_redis = _FakeRedis()
    id_cache = RedisIdentityAuthCache(cast(RedisClientProtocol, fake_redis), clock=clock)
    edge_cache = RedisEdgeAuthCache(cast(RedisClientProtocol, fake_redis), clock=clock)

    config = EdgeConfig(
        identity_url="http://identity.local",
        router_url="http://router.local",
        content_url="http://content.local",
        signing_key=TEST_KEY,
        verify_timeout_s=0.5,
        forward_unauthenticated_graphql=True,
    )
    edge_app = create_edge_app(
        config=config,
        auth_cache=edge_cache,
        identity_transport=counting_identity_transport,
        router_transport=httpx.ASGITransport(app=router_app),
        content_transport=httpx.ASGITransport(app=content_app),
    )

    user1 = accounts.users[1]
    tok1 = tokens.issue(user1)
    spoofed_principal = sign_for_test(999)

    with TestClient(edge_app) as client:
        assert client.get("/health").json() == {"status": "ok"}

        # 1. Guest with spoofed x-principal & x-auth-error -> both stripped!
        guest_gql = client.post(
            "/graphql",
            json={"query": "{ ping }"},
            headers={
                "x-principal": spoofed_principal,
                "x-auth-error": "UNAUTHENTICATED",
                "x-request-id": "req-guest-1",
            },
        )
        assert guest_gql.status_code == 200
        assert guest_gql.headers["x-request-id"] == "req-guest-1"
        assert router_captured[-1]["x-principal"] is None
        assert router_captured[-1]["x-auth-error"] is None
        assert router_captured[-1]["x-request-id"] == "req-guest-1"

        # 2. Invalid token on POST /graphql -> HTTP 200 UNAUTHENTICATED + x-auth-error forwarded
        bad_gql = client.post(
            "/graphql",
            json={"query": "{ ping }"},
            headers={"Authorization": "Bearer bogus.token", "x-principal": spoofed_principal},
        )
        assert bad_gql.status_code == 200
        assert bad_gql.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        assert router_captured[-1]["x-principal"] is None
        assert router_captured[-1]["x-auth-error"] == "UNAUTHENTICATED"
        assert counting_identity_transport.verify_calls == 1

        # 3. Invalid token on GET/POST /media/* -> HTTP 401 JSON directly (content not called)
        content_count_before = len(content_captured)
        for method, path in (("GET", "/media/111"), ("POST", "/media/uploads")):
            media_bad = client.request(
                method,
                path,
                headers={"Authorization": "Bearer bogus.token", "x-principal": spoofed_principal},
            )
            assert media_bad.status_code == 401
            assert media_bad.json()["error"]["code"] == "UNAUTHENTICATED"
        assert len(content_captured) == content_count_before

        # 4. Guest GET /media/{id} -> proxied without x-principal, spoofed header stripped
        guest_media = client.get(
            "/media/asset-1",
            headers={"x-principal": spoofed_principal, "x-request-id": "req-media-guest"},
        )
        assert guest_media.status_code == 200
        assert content_captured[-1]["x-principal"] is None
        assert content_captured[-1]["x-request-id"] == "req-media-guest"

        # Guest POST /media/uploads -> 401 UNAUTHENTICATED
        guest_upload = client.post("/media/uploads")
        assert guest_upload.status_code == 401
        assert guest_upload.json()["error"]["code"] == "UNAUTHENTICATED"

        # 5. Valid token: first request is cache miss (calls /internal/auth/verify),
        #    second request is cache hit (0 extra /internal/auth/verify calls)!
        calls_before = counting_identity_transport.verify_calls
        valid_gql_1 = client.post(
            "/graphql",
            json={"query": "{ ping }"},
            headers={
                "Authorization": f"Bearer {tok1.raw}",
                "x-principal": spoofed_principal,
            },
        )
        assert valid_gql_1.status_code == 200
        assert counting_identity_transport.verify_calls == calls_before + 1
        forwarded_principal = verify(router_captured[-1]["x-principal"], TEST_KEY)
        assert forwarded_principal == Principal(user_id=1, jti=tok1.jti, version=2)

        # Second request (POST /media/uploads) -> cache HIT! Verify calls unchanged!
        upload_resp = client.post(
            "/media/uploads",
            headers={
                "Authorization": f"Bearer {tok1.raw}",
                "x-principal": spoofed_principal,
                "x-request-id": "req-upload-1",
            },
            files={"file": ("photo.png", b"png-bytes", "image/png")},
            data={"purpose": "POST"},
        )
        assert upload_resp.status_code == 201
        assert counting_identity_transport.verify_calls == calls_before + 1
        assert content_captured[-1]["x-request-id"] == "req-upload-1"
        upload_principal = verify(content_captured[-1]["x-principal"], TEST_KEY)
        assert upload_principal == Principal(user_id=1, jti=tok1.jti, version=2)
        assert b"png-bytes" in content_captured[-1]["body"]

        # 6. Write-through logout via RedisIdentityAuthCache invalidates Edge cache immediately!
        id_cache.write_logout(tok1.jti, tok1.expires_at, now=clock.now())
        after_logout_media = client.get(
            "/media/asset-1",
            headers={"Authorization": f"Bearer {tok1.raw}"},
        )
        assert after_logout_media.status_code == 401
        assert after_logout_media.json()["error"]["code"] == "UNAUTHENTICATED"
        assert counting_identity_transport.verify_calls == calls_before + 1

        after_logout_gql = client.post(
            "/graphql",
            json={"query": "{ ping }"},
            headers={"Authorization": f"Bearer {tok1.raw}"},
        )
        assert after_logout_gql.status_code == 200
        assert after_logout_gql.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        assert counting_identity_transport.verify_calls == calls_before + 1

        # 7. Write-through password change (token_version bump) invalidates another cached token!
        user2 = accounts.users[2]
        tok2 = tokens.issue(user2)
        ok_u2 = client.post(
            "/graphql",
            json={"query": "{ ping }"},
            headers={"Authorization": f"Bearer {tok2.raw}"},
        )
        assert ok_u2.status_code == 200
        assert counting_identity_transport.verify_calls == calls_before + 2

        id_cache.write_token_version(user2.id, user2.token_version + 1)
        rejected_u2 = client.get(
            "/media/asset-1",
            headers={"Authorization": f"Bearer {tok2.raw}"},
        )
        assert rejected_u2.status_code == 401
        assert rejected_u2.json()["error"]["code"] == "UNAUTHENTICATED"
        assert counting_identity_transport.verify_calls == calls_before + 2

    assert reader.calls == []


def test_edge_proxy_direct_graphql_block_mode_and_e2e_identity_subgraph() -> None:
    """Edge supports direct HTTP 200 GraphQL rejection and real ASGI forwarding to Identity."""
    identity_app, tokens, accounts, _, reader, _ = _make_identity_fixture()
    router_calls = 0

    def _counting_router(request: httpx.Request) -> httpx.Response:
        nonlocal router_calls
        router_calls += 1
        return httpx.Response(200, json={"data": {"unexpected": True}})

    # Mode A: forward_unauthenticated_graphql=False blocks before calling router
    edge_direct = create_edge_app(
        config=EdgeConfig(
            signing_key=TEST_KEY,
            forward_unauthenticated_graphql=False,
        ),
        auth_cache=InMemoryEdgeAuthCache(),
        identity_transport=httpx.ASGITransport(app=identity_app),
        router_transport=httpx.MockTransport(_counting_router),
        content_transport=httpx.ASGITransport(app=_make_mock_content_app([])),
    )
    with TestClient(edge_direct) as client:
        resp = client.post(
            "/graphql",
            json={"query": "{ _service { sdl } }"},
            headers={"Authorization": "Bearer bad-token"},
        )
        assert resp.status_code == 200
        assert resp.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
        assert router_calls == 0

    # Mode B: Edge forwarding directly to Identity subgraph ASGI app
    edge_to_identity = create_edge_app(
        config=EdgeConfig(signing_key=TEST_KEY, forward_unauthenticated_graphql=True),
        auth_cache=InMemoryEdgeAuthCache(),
        identity_transport=httpx.ASGITransport(app=identity_app),
        router_transport=httpx.ASGITransport(app=identity_app),
        content_transport=httpx.ASGITransport(app=_make_mock_content_app([])),
    )
    tok3 = tokens.issue(accounts.users[3])
    with TestClient(edge_to_identity) as client:
        bad_resp = client.post(
            "/graphql",
            json={"query": "{ _service { sdl } }"},
            headers={"Authorization": "Bearer invalid"},
        )
        assert bad_resp.status_code == 200
        assert bad_resp.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"

        query = (
            "query($reps: [_Any!]!) { "
            "_entities(representations: $reps) { ... on PublicUser { id displayName avatarUrl } } "
            "}"
        )
        ok_resp = client.post(
            "/graphql",
            json={"query": query, "variables": {"reps": [{"__typename": "PublicUser", "id": "3"}]}},
            headers={"Authorization": f"Bearer {tok3.raw}"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["data"]["_entities"] == [
            {
                "id": "3",
                "displayName": "Chi",
                "avatarUrl": "/media/22222222-2222-4222-8222-000000000002",
            }
        ]
        assert reader.calls == [[3]]


def test_redis_auth_cache_facade_and_error_fallback() -> None:
    """`WriteThroughAuthFacade` updates Redis keys and cache tolerates `RedisError`."""
    clock = FixedClock(datetime(2026, 12, 12, 12, 0, tzinfo=UTC))
    config = IdentityConfig(jwt_secret=secrets.token_hex(32), otp_pepper=secrets.token_hex(16))
    tokens = SessionTokenService(config, clock)
    user = _make_user(7, display_name="Hiếu", token_version=4)
    accounts = _FakeAccounts({7: user})
    sessions = _FakeSessions()
    identity_svc = IdentityService(accounts, sessions, tokens)

    fake_redis = _FakeRedis()
    id_cache = RedisIdentityAuthCache(cast(RedisClientProtocol, fake_redis), clock=clock)
    edge_cache = RedisEdgeAuthCache(cast(RedisClientProtocol, fake_redis), clock=clock)
    facade = WriteThroughAuthFacade(identity_svc, tokens, id_cache, clock=clock)

    issued = facade.issue_on_login(user)
    assert id_cache.get_token_version(7) == 4
    assert not id_cache.is_inactive(7)

    # Edge with jwt_secret hits cache immediately without calling /internal/auth/verify!
    hit = edge_cache.lookup_token(issued.raw, jwt_secret=config.jwt_secret)
    assert hit.status == CacheStatus.HIT
    assert hit.principal == Principal(user_id=7, jti=issued.jti, version=4)

    # Logout writes revocation with remaining TTL
    facade.revoke_on_logout(issued.raw)
    assert id_cache.is_revoked(issued.jti)
    revoked_lookup = edge_cache.lookup_token(issued.raw, jwt_secret=config.jwt_secret)
    assert revoked_lookup.status == CacheStatus.INVALID

    # Password change bumps token_version
    facade.record_password_changed(7, 5)
    assert id_cache.get_token_version(7) == 5

    # Deactivation marks user inactive
    facade.record_user_deactivated(7)
    assert id_cache.is_inactive(7)

    # RedisError degrades gracefully to cache miss / safe defaults
    broken_redis = _FakeRedis(fail_on_op=True)
    broken_id_cache = RedisIdentityAuthCache(cast(RedisClientProtocol, broken_redis), clock=clock)
    broken_edge_cache = RedisEdgeAuthCache(cast(RedisClientProtocol, broken_redis), clock=clock)
    broken_id_cache.write_login(7, 4)
    broken_id_cache.write_logout(issued.jti, issued.expires_at, now=clock.now())
    broken_id_cache.write_token_version(7, 5)
    broken_id_cache.write_deactivated(7)
    assert broken_id_cache.get_token_version(7) is None
    assert broken_id_cache.is_revoked(issued.jti) is False
    assert broken_id_cache.is_inactive(7) is False
    assert broken_edge_cache.lookup_token(issued.raw).status == CacheStatus.MISS

    # In-memory cache also works cleanly
    mem_id = InMemoryIdentityAuthCache(clock=clock)
    mem_id.write_login(7, 1)
    assert mem_id.get_token_version(7) == 1
    mem_id.write_logout(issued.jti, issued.expires_at, now=clock.now())
    assert mem_id.is_revoked(issued.jti)
    _ = cast(Redis, fake_redis)


def test_sql_public_user_batch_reader_compiles_single_in_query() -> None:
    """`SqlPublicUserBatchReader` issues a single `SELECT ... FROM users WHERE id IN (...)`."""
    avatar_uuid = UUID("33333333-3333-4333-8333-000000000003")
    executed_sql: list[str] = []

    class _FakeResult:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def all(self) -> list[tuple[Any, ...]]:
            return self._rows

    class _FakeSqlSession:
        def execute(self, stmt: Any) -> _FakeResult:
            compiled = stmt.compile()
            executed_sql.append(str(compiled))
            return _FakeResult(
                [
                    (10, "Duy", avatar_uuid, ["displayName", "avatarUrl"], True, "duy", "bio"),
                    (11, "Đức", None, ["displayName"], True, None, None),
                ]
            )

    reader = SqlPublicUserBatchReader(cast(Session, _FakeSqlSession()))
    result = reader.batch_get([10, 11, 10])
    assert len(executed_sql) == 1
    assert "FROM users" in executed_sql[0]
    assert "users.id IN" in executed_sql[0]
    assert set(result) == {10, 11}
    assert result[10].display_name == "Duy"
    assert result[10].avatar_media_id == avatar_uuid
    assert result[10].username == "duy" and result[10].bio == "bio"
    assert result[11].public_profile_fields == ("displayName",)


def test_identity_worker_advisory_lock_and_purge_jobs(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`purge_expired_reset_requests`, `purge_expired_revocations`, and `main()` use locks."""
    now = datetime(2026, 12, 12, 14, 0, tzinfo=UTC)
    statements: list[tuple[str, dict[str, Any]]] = []

    class _ScalarWrap:
        def __init__(self, value: Any) -> None:
            self._value = value

        def scalar_one(self) -> Any:
            return self._value

    class _MockDbSession:
        def __init__(self, *, lock_acquired: bool, deleted_ids: list[Any]) -> None:
            self.lock_acquired = lock_acquired
            self.deleted_ids = deleted_ids
            self.committed = False
            self.rolled_back = False
            self.closed = False

        def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _ScalarWrap:
            sql_text = str(stmt)
            statements.append((sql_text, params or {}))
            if "pg_try_advisory_lock" in sql_text:
                return _ScalarWrap(self.lock_acquired)
            if "pg_advisory_unlock" in sql_text:
                return _ScalarWrap(True)
            return _ScalarWrap(None)

        def scalars(self, stmt: Any) -> list[Any]:
            compiled = str(stmt.compile())
            statements.append((compiled, {}))
            return list(self.deleted_ids)

        def commit(self) -> None:
            self.committed = True

        def rollback(self) -> None:
            self.rolled_back = True

        def invalidate(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    # 1. When advisory lock is NOT acquired -> SKIPPED, no DELETE executed
    skipped_sessions: list[_MockDbSession] = []

    def _skipped_factory() -> Session:
        s = _MockDbSession(lock_acquired=False, deleted_ids=[])
        skipped_sessions.append(s)
        return cast(Session, s)

    res_skip_1 = purge_expired_reset_requests(_skipped_factory, now=now)
    res_skip_2 = purge_expired_revocations(_skipped_factory, now=now)
    assert res_skip_1.status == "SKIPPED" and res_skip_1.processed == 0
    assert res_skip_2.status == "SKIPPED" and res_skip_2.processed == 0
    assert any(
        "pg_try_advisory_lock" in sql and params.get("name") == PURGE_RESET_REQUESTS_JOB
        for sql, params in statements
    )
    assert any(
        "pg_try_advisory_lock" in sql and params.get("name") == PURGE_REVOCATIONS_JOB
        for sql, params in statements
    )
    assert not any("DELETE" in sql for sql, _ in statements)
    assert all(s.closed for s in skipped_sessions)

    # 2. When advisory lock IS acquired -> DELETE runs, commits, unlocks
    statements.clear()
    active_sessions: list[_MockDbSession] = []

    def _active_factory() -> Session:
        s = _MockDbSession(lock_acquired=True, deleted_ids=[101, 102])
        active_sessions.append(s)
        return cast(Session, s)

    res_ok_1 = purge_expired_reset_requests(_active_factory, now=now, lock=JobLock(_active_factory))
    assert res_ok_1.status == "SUCCESS"
    assert res_ok_1.processed == 2
    assert any("DELETE FROM password_resets" in sql for sql, _ in statements)
    assert any("pg_advisory_unlock" in sql for sql, _ in statements)

    statements.clear()
    res_ok_2 = purge_expired_revocations(_active_factory, now=now, lock=JobLock(_active_factory))
    assert res_ok_2.status == "SUCCESS"
    assert res_ok_2.processed == 2
    assert any("DELETE FROM revoked_tokens" in sql for sql, _ in statements)
    assert any("pg_advisory_unlock" in sql for sql, _ in statements)
    assert any(s.committed for s in active_sessions)
    assert all(s.closed for s in active_sessions)

    # 3. Lock contention context manager (Free vs Busy) + main() CLI
    class _BusyLock:
        @contextmanager
        def acquire(self, name: str) -> Iterator[bool]:
            _ = name
            yield False

    busy_res = purge_expired_reset_requests(_active_factory, now=now, lock=_BusyLock())
    assert busy_res.status == "SKIPPED"

    class _DummyEngine:
        def __init__(self) -> None:
            self.disposed = False

        def dispose(self) -> None:
            self.disposed = True

    dummy_engine = _DummyEngine()
    monkeypatch.setattr("tomateto.services.identity.worker.make_engine", lambda url: dummy_engine)
    monkeypatch.setattr(
        "tomateto.services.identity.worker.build_session_factory",
        lambda eng: _active_factory,
    )
    rc = worker_main(["--job", "all"])
    assert rc == 0
    assert dummy_engine.disposed
    output = json.loads(capsys.readouterr().out)
    assert [item["job"] for item in output] == [
        PURGE_RESET_REQUESTS_JOB,
        PURGE_REVOCATIONS_JOB,
    ]
    assert all(item["status"] == "SUCCESS" and item["processed"] == 2 for item in output)
