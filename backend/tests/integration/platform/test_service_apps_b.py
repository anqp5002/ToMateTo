"""Sprint B integration tests for standalone service apps, DataLoader, B-An3, and workers."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.errors import INTEGRATION_UNAVAILABLE, NOT_FOUND, UNAUTHENTICATED
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.http_principal import (
    NullSessionVerifier,
    optional_http_principal,
    read_http_principal,
    require_http_principal,
)
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.job_lock import JobLock
from tomateto.service_kit.principal import TEST_KEY, Principal, sign_for_test
from tomateto.service_kit.run_consumers import main as run_consumers_main
from tomateto.service_kit.run_relay import main as run_relay_main
from tomateto.service_kit.stream import InMemoryStreamTransport
from tomateto.service_kit.testing import FakeInternalClient
from tomateto.services.content.app import create_app as create_content_app
from tomateto.services.content.integration.media_storage import LocalMediaStorage
from tomateto.services.discovery.app import create_app as create_discovery_app
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.dataaccess.trending_repository import ScoredPost
from tomateto.services.discovery.domain.trending import TrendingRun
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion
from tomateto.services.discovery.worker import (
    JOB_NAME,
    JobStatus,
    run_refresh_trending_snapshot,
)
from tomateto.services.notification.app import create_app as create_notification_app
from tomateto.services.social.app import InternalPostVisibility
from tomateto.services.social.app import create_app as create_social_app
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.domain.collection import Collection


class _FakeResult:
    def __init__(
        self,
        *,
        rows: list[dict[str, Any]] | None = None,
        tuples: list[Any] | None = None,
        scalars_list: list[Any] | None = None,
        scalar_val: Any = None,
        rowcount: int = 0,
    ) -> None:
        self._rows = rows or []
        self._tuples = tuples or []
        self._scalars = scalars_list or []
        self._scalar = scalar_val
        self.rowcount = rowcount

    def mappings(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        if self._rows:
            return self._rows
        if self._tuples:
            return self._tuples
        return self._scalars

    def first(self) -> Any:
        items = self.all()
        return items[0] if items else None

    def one(self) -> Any:
        return self.all()[0]

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar_one_or_none(self) -> Any:
        if self._tuples:
            return self._tuples[0][0]
        return self._scalar

    def scalars(self) -> _FakeResult:
        return self

    def __iter__(self) -> Iterator[Any]:
        return iter(self.all())


class _FakeNestedTx:
    def __enter__(self) -> _FakeNestedTx:
        return self

    def __exit__(self, *_: object) -> None:
        return None


class _FakeSession:
    """In-memory SQLAlchemy Session double capturing SQL statements and mutations."""

    def __init__(self) -> None:
        self.closed = False
        self.committed = 0
        self.rolled_back = 0
        self.invalidated = False
        self.added: list[Any] = []
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.outbox_rows: list[dict[str, Any]] = []
        self.processed_events: set[tuple[str, str]] = set()
        self.notifications: list[Any] = []
        self.blocks: dict[int, list[int]] = {}
        self.likes_by_post: dict[int, set[int]] = {}
        self.saved_by_user: dict[int, set[int]] = {}
        self.default_collections: dict[int, Collection] = {}
        self.advisory_lock_granted = True
        self.xact_lock_granted = True
        self.trending_runs: list[TrendingRun] = []
        self.search_docs: list[dict[str, Any]] = []
        self.engagement_scores: list[ScoredPost] = []
        self.unread_notifications: dict[int, int] = {}
        self.media_assets: dict[Any, dict[str, Any]] = {}
        self._seq = 100

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        bound = dict(params or {})
        self.queries.append((sql, bound))
        lower = sql.lower()

        if "pg_try_advisory_lock" in lower:
            return _FakeResult(scalar_val=self.advisory_lock_granted)
        if "pg_advisory_unlock" in lower:
            return _FakeResult(scalar_val=True)
        if "pg_try_advisory_xact_lock" in lower:
            return _FakeResult(scalar_val=self.xact_lock_granted)

        if "from outbox" in lower and "published_at is null" in lower:
            unpublished = [dict(r) for r in self.outbox_rows if r.get("published_at") is None]
            return _FakeResult(rows=unpublished)
        if "update outbox" in lower and "set published_at" in lower:
            target_id = bound.get("id")
            for row in self.outbox_rows:
                if row["id"] == target_id:
                    row["published_at"] = bound.get("published_at")
            return _FakeResult(rowcount=1)
        if "insert into outbox" in lower:
            self.outbox_rows.append(
                {
                    "id": bound["id"],
                    "type": bound["type"],
                    "version": bound["version"],
                    "producer": bound["producer"],
                    "occurred_at": bound["occurred_at"],
                    "data": json.loads(bound["data"])
                    if isinstance(bound["data"], str)
                    else bound["data"],
                    "published_at": None,
                }
            )
            return _FakeResult(rowcount=1)

        if "insert into processed_events" in lower:
            key = (str(bound["consumer"]), str(bound["event_id"]))
            if key in self.processed_events:
                return _FakeResult(tuples=[])
            self.processed_events.add(key)
            return _FakeResult(tuples=[(bound["event_id"],)])

        if "from user_blocks" in lower:
            uid = int(bound.get("user_id", 0))
            return _FakeResult(scalars_list=list(self.blocks.get(uid, [])))

        if "insert into likes" in lower:
            uid = int(bound.get("user_id", 0))
            pid = int(bound.get("post_id", 0))
            if uid == 0 or pid == 0:
                # Extract from compiled SQLAlchemy insert values when available.
                compiled = statement.compile()
                uid = int(compiled.params.get("user_id", uid))
                pid = int(compiled.params.get("post_id", pid))
            likers = self.likes_by_post.setdefault(pid, set())
            if uid in likers:
                return _FakeResult(tuples=[])
            likers.add(uid)
            return _FakeResult(tuples=[(uid,)])

        if "delete from likes" in lower:
            compiled = statement.compile()
            uid = int(compiled.params.get("user_id_1", 0))
            pid = int(compiled.params.get("post_id_1", 0))
            likers = self.likes_by_post.setdefault(pid, set())
            existed = uid in likers
            likers.discard(uid)
            return _FakeResult(rowcount=1 if existed else 0)

        if "count(" in lower and "from likes" in lower:
            return _FakeResult(scalar_val=sum(len(v) for v in self.likes_by_post.values()))

        if "insert into collection_items" in lower:
            compiled = statement.compile()
            pid = int(compiled.params.get("post_id", 0))
            cid = int(compiled.params.get("collection_id", 0))
            owner_id = next(
                (uid for uid, col in self.default_collections.items() if col.id == cid),
                0,
            )
            saved = self.saved_by_user.setdefault(owner_id, set())
            if pid in saved:
                return _FakeResult(tuples=[])
            saved.add(pid)
            return _FakeResult(tuples=[(pid,)])

        if "from notifications" in lower and "count(" in lower:
            compiled = statement.compile()
            uid = int(compiled.params.get("user_id_1", 0))
            return _FakeResult(scalar_val=self.unread_notifications.get(uid, 0))

        if "from trending_runs" in lower:
            return _FakeResult(scalars_list=[])

        if "from search_documents sd cross join bounds" in lower:
            rows = [
                {
                    "post_id": s.post_id,
                    "dish_id": s.dish_id,
                    "new_post": 1,
                    "post_score": s.post_score,
                    "dish_score": s.dish_score,
                    "tag_ids": list(s.tag_ids),
                }
                for s in self.engagement_scores
            ]
            return _FakeResult(rows=rows)

        if "from search_documents" in lower and "for share" in lower:
            ids = bound.get("ids", [])
            rows = [
                type(
                    "LockedRow",
                    (),
                    {"post_id": s.post_id, "dish_id": s.dish_id, "is_hidden": False},
                )()
                for s in self.engagement_scores
                if s.post_id in ids
            ]
            return _FakeResult(tuples=rows)

        if "from rm_dishes" in lower and "for key share" in lower:
            dish_ids = sorted({s.dish_id for s in self.engagement_scores})
            return _FakeResult(scalars_list=dish_ids)

        if "insert into media_assets" in lower:
            compiled = statement.compile()
            row = dict(compiled.params)
            self.media_assets[row["id"]] = row
            return _FakeResult(rows=[row])

        if "from media_assets" in lower:
            compiled = statement.compile()
            asset_id = compiled.params.get("id_1")
            found = self.media_assets.get(asset_id)
            return _FakeResult(rows=[found] if found is not None else [])

        if "from posts" in lower or "from search_documents" in lower or "from rm_dishes" in lower:
            return _FakeResult(rows=[], tuples=[], scalars_list=[])

        return _FakeResult(rows=[], tuples=[], scalars_list=[], scalar_val=0)

    def scalar(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        return self.execute(statement, params).scalar_one()

    def scalars(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        return self.execute(statement, params)

    def add(self, obj: Any) -> None:
        self._seq += 1
        if getattr(obj, "id", None) is None:
            obj.id = self._seq
        self.added.append(obj)
        if isinstance(obj, TrendingRun):
            self.trending_runs.append(obj)
        if type(obj).__name__ == "Notification":
            self.notifications.append(obj)

    def add_all(self, objs: list[Any]) -> None:
        for obj in objs:
            self.add(obj)

    def flush(self) -> None:
        return None

    def refresh(self, obj: Any) -> None:
        _ = obj

    def begin_nested(self) -> _FakeNestedTx:
        return _FakeNestedTx()

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1

    def invalidate(self) -> None:
        self.invalidated = True

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _make_session_factory(session: _FakeSession) -> Any:
    def _factory() -> Session:
        return cast(Session, session)

    return _factory


def _make_dummy_request(headers: dict[str, str]) -> Request:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/test",
        "headers": raw_headers,
    }
    return Request(scope)


def test_http_principal_helpers_verify_and_reject() -> None:
    """`http_principal` validates `x-principal` and rejects `x-auth-error` or bad signatures."""
    signed = sign_for_test(42)
    req_ok = _make_dummy_request({"x-principal": signed, "x-request-id": "req-1"})
    principal, auth_err = read_http_principal(req_ok, key=TEST_KEY)
    assert auth_err is None
    assert principal is not None
    assert principal.user_id == 42
    assert require_http_principal(req_ok, key=TEST_KEY).user_id == 42

    req_guest = _make_dummy_request({})
    assert optional_http_principal(req_guest, key=TEST_KEY) is None
    with pytest.raises(Exception) as exc_guest:
        require_http_principal(req_guest, key=TEST_KEY)
    assert getattr(exc_guest.value, "code", None) == UNAUTHENTICATED

    req_auth_err = _make_dummy_request({"x-principal": signed, "x-auth-error": "UNAUTHENTICATED"})
    p_err, err_obj = read_http_principal(req_auth_err, key=TEST_KEY)
    assert p_err is None
    assert err_obj is not None and err_obj.code == UNAUTHENTICATED
    with pytest.raises(Exception) as exc_err:
        optional_http_principal(req_auth_err, key=TEST_KEY)
    assert getattr(exc_err.value, "code", None) == UNAUTHENTICATED

    req_bad = _make_dummy_request({"x-principal": "tampered.signature"})
    p_bad, err_bad = read_http_principal(req_bad, key=TEST_KEY)
    assert p_bad is None
    assert err_bad is not None and err_bad.code == UNAUTHENTICATED


def test_four_standalone_service_apps_health_graphql_and_x_auth_error(tmp_path: Path) -> None:
    """All 4 standalone apps serve `/health` 200, `/graphql`, and `x-auth-error` HTTP 200."""
    fake_session = _FakeSession()
    fake_session.unread_notifications[77] = 5
    sf = _make_session_factory(fake_session)
    auth_headers = {"x-principal": sign_for_test(77)}
    bad_auth_headers = {"x-auth-error": UNAUTHENTICATED}

    content_app = create_content_app(
        session_factory=sf,
        internal_principal_key=TEST_KEY,
        media_storage=LocalMediaStorage(tmp_path),
    )
    social_app = create_social_app(session_factory=sf, internal_principal_key=TEST_KEY)
    notification_app = create_notification_app(session_factory=sf, internal_principal_key=TEST_KEY)
    discovery_app = create_discovery_app(
        session_factory=sf,
        internal_principal_key=TEST_KEY,
        ai_provider=AiAdapterFake(AiCompletion(content="Xin chào")),
        config=AssistantConfig(
            provider_url="https://ai.local",
            provider_key="k",
            timeout_seconds=1.0,
            default_latitude=21.0,
            default_longitude=105.8,
            tags_enabled=False,
            circuit_breaker_enabled=False,
            circuit_failure_threshold=3,
            circuit_recovery_seconds=30.0,
        ),
    )

    apps_and_queries: list[tuple[str, Any, str, str]] = [
        (
            "content",
            content_app,
            "query { feed(mode: LATEST) { pageInfo { hasNextPage } } }",
            "feed",
        ),
        ("social", social_app, "query { _service { sdl } }", "_service"),
        (
            "notification",
            notification_app,
            "query { unreadNotificationCount "
            "notificationConsumerStatus { service subscribedEvents } }",
            "unreadNotificationCount",
        ),
        (
            "discovery",
            discovery_app,
            "query { trending { state pageInfo { hasNextPage } } }",
            "trending",
        ),
    ]

    for service_name, app_instance, query, expected_key in apps_and_queries:
        with TestClient(app_instance) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "service": service_name}

            ok_resp = client.post("/graphql", json={"query": query}, headers=auth_headers)
            assert ok_resp.status_code == 200
            ok_body = ok_resp.json()
            assert "errors" not in ok_body, f"{service_name} unexpected GraphQL error: {ok_body}"
            assert expected_key in ok_body["data"]

            err_resp = client.post("/graphql", json={"query": query}, headers=bad_auth_headers)
            assert err_resp.status_code == 200
            err_body = err_resp.json()
            assert err_body["data"] is None
            assert err_body["errors"][0]["extensions"]["code"] == UNAUTHENTICATED

    from tomateto.services.discovery.federation import export_sdl as export_discovery_sdl

    discovery_sdl = export_discovery_sdl()
    for required_field in (
        'type Post @key(fields: "id", resolvable: false)',
        "search(",
        "trending(",
        "assistantSessions(",
        "assistantHistory(",
        "askAssistant(",
        "retryAssistant(",
    ):
        assert required_field in discovery_sdl

    # Verify /media/uploads on standalone content app uses x-principal and rejects x-auth-error 401.
    from io import BytesIO

    buf = BytesIO()
    Image.new("RGB", (16, 16), "red").save(buf, format="PNG")
    with TestClient(content_app) as content_client:
        unauth_media = content_client.post(
            "/media/uploads",
            headers=bad_auth_headers,
            files={"file": ("dish.png", buf.getvalue(), "image/png")},
            data={"purpose": "POST"},
        )
        assert unauth_media.status_code == 401
        assert unauth_media.json()["error"]["code"] == UNAUTHENTICATED

        ok_upload = content_client.post(
            "/media/uploads",
            headers=auth_headers,
            files={"file": ("dish.png", buf.getvalue(), "image/png")},
            data={"purpose": "POST"},
        )
        assert ok_upload.status_code == 201
        upload_id = ok_upload.json()["uploadId"]
        ok_download = content_client.get(f"/media/{upload_id}", headers=auth_headers)
        assert ok_download.status_code == 200
        assert ok_download.headers["content-type"] == "image/jpeg"


def test_b_an3_social_internal_post_visibility_hidden_and_404_return_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B-An3: hidden or missing posts via `/internal/posts/{id}/visible` return `NOT_FOUND`."""
    fake_session = _FakeSession()
    sf = _make_session_factory(fake_session)
    fake_client = FakeInternalClient("http://content.internal")

    social_app = create_social_app(
        session_factory=sf,
        internal_principal_key=TEST_KEY,
        content_client=fake_client,
    )
    viewer_headers = {"x-principal": sign_for_test(30)}

    # Stub SocialInteractionService collection lookup so savePost focuses on PostVisibility.
    monkeypatch.setattr(
        CollectionRepository,
        "find_default",
        lambda self, user_id: Collection(
            id=9, user_id=user_id, name="Đã lưu", name_normalized="da luu", is_default=True
        ),
    )
    monkeypatch.setattr(CollectionRepository, "add_item", lambda self, col_id, post_id: True)

    like_mutation = """
    mutation SetLike($postId: ID!, $liked: Boolean!) {
      setLike(postId: $postId, liked: $liked) { postId liked likeCount }
    }
    """
    save_mutation = """
    mutation SavePost($postId: ID!) {
      savePost(postId: $postId) { saved collectionId }
    }
    """

    with TestClient(social_app) as client:
        # 1. Content returns {"visible": false} -> setLike & savePost return NOT_FOUND
        fake_client.set_response(
            "GET",
            "/internal/posts/501/visible",
            {"visible": False, "authorId": "12"},
            status_code=200,
        )
        res_like_hidden = client.post(
            "/graphql",
            json={"query": like_mutation, "variables": {"postId": "501", "liked": True}},
            headers=viewer_headers,
        )
        assert res_like_hidden.status_code == 200
        assert res_like_hidden.json()["errors"][0]["extensions"]["code"] == NOT_FOUND

        res_save_hidden = client.post(
            "/graphql",
            json={"query": save_mutation, "variables": {"postId": "501"}},
            headers=viewer_headers,
        )
        assert res_save_hidden.status_code == 200
        assert res_save_hidden.json()["errors"][0]["extensions"]["code"] == NOT_FOUND
        assert fake_client.calls[-1].path == "/internal/posts/501/visible?viewer=30"

        # 2. Content returns 404 -> setLike & savePost return NOT_FOUND
        fake_client.set_response(
            "GET",
            "/internal/posts/502/visible",
            {"code": NOT_FOUND},
            status_code=404,
        )
        res_like_404 = client.post(
            "/graphql",
            json={"query": like_mutation, "variables": {"postId": "502", "liked": True}},
            headers=viewer_headers,
        )
        assert res_like_404.status_code == 200
        assert res_like_404.json()["errors"][0]["extensions"]["code"] == NOT_FOUND

        res_save_404 = client.post(
            "/graphql",
            json={"query": save_mutation, "variables": {"postId": "502"}},
            headers=viewer_headers,
        )
        assert res_save_404.status_code == 200
        assert res_save_404.json()["errors"][0]["extensions"]["code"] == NOT_FOUND

        # 3. Content returns 503 -> fail-closed INTEGRATION_UNAVAILABLE
        fake_client.set_response(
            "GET",
            "/internal/posts/503/visible",
            {"code": INTEGRATION_UNAVAILABLE},
            status_code=503,
        )
        res_like_503 = client.post(
            "/graphql",
            json={"query": like_mutation, "variables": {"postId": "503", "liked": True}},
            headers=viewer_headers,
        )
        assert res_like_503.status_code == 200
        assert res_like_503.json()["errors"][0]["extensions"]["code"] == INTEGRATION_UNAVAILABLE

        # 4. Content returns {"visible": true, "authorId": "12"} -> setLike & savePost succeed
        fake_client.set_response(
            "GET",
            "/internal/posts/504/visible",
            {"visible": True, "authorId": "12"},
            status_code=200,
        )
        res_like_ok = client.post(
            "/graphql",
            json={"query": like_mutation, "variables": {"postId": "504", "liked": True}},
            headers=viewer_headers,
        )
        assert res_like_ok.status_code == 200
        assert res_like_ok.json()["data"]["setLike"] == {
            "postId": "504",
            "liked": True,
            "likeCount": 1,
        }
        res_save_ok = client.post(
            "/graphql",
            json={"query": save_mutation, "variables": {"postId": "504"}},
            headers=viewer_headers,
        )
        assert res_save_ok.status_code == 200
        assert res_save_ok.json()["data"]["savePost"] == {
            "saved": True,
            "collectionId": "9",
        }

    # Also verify real `InternalClient` + `httpx.MockTransport` path for `InternalPostVisibility`.
    seen_requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path == "/internal/posts/601/visible":
            return httpx.Response(200, json={"visible": False, "authorId": "12"})
        if request.url.path == "/internal/posts/602/visible":
            return httpx.Response(404, json={"code": NOT_FOUND})
        return httpx.Response(200, json={"visible": True, "authorId": "12"})

    http_client = InternalClient(
        "http://content.local",
        signing_key=TEST_KEY,
        transport=httpx.MockTransport(_handler),
    )

    class _DummyScope:
        session_verifier = NullSessionVerifier()

    ctx = RequestContext(
        principal=Principal(user_id=30, jti=uuid4(), version=0),
        scope=_DummyScope(),
        clock=FixedClock(datetime(2026, 12, 12, tzinfo=UTC)),
        request_id="req-b-an3",
    )
    visibility = InternalPostVisibility(http_client, ctx=ctx)
    assert visibility.find_visible(601, 30, excluded_user_ids=frozenset()) is None
    assert visibility.find_visible(602, 30, excluded_user_ids=frozenset()) is None
    visible = visibility.find_visible(603, 30, excluded_user_ids=frozenset())
    assert visible is not None and visible.post_id == 603 and visible.author_id == 12
    assert len(seen_requests) == 3
    assert seen_requests[0].headers.get("x-principal") is not None
    assert seen_requests[0].headers.get("x-request-id") == "req-b-an3"


def test_social_federation_entities_uses_single_batch_dataloader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_entities` for 3 `Post` keys invokes repository batch queries exactly once (no N+1)."""
    fake_session = _FakeSession()
    social_app = create_social_app(
        session_factory=_make_session_factory(fake_session),
        internal_principal_key=TEST_KEY,
    )

    counts_calls: list[list[int]] = []
    liked_calls: list[tuple[int | None, list[int]]] = []
    saved_calls: list[tuple[int | None, list[int]]] = []

    def _fake_counts(self: LikeRepository, post_ids: list[int]) -> dict[int, int]:
        _ = self
        counts_calls.append(list(post_ids))
        return {101: 4, 102: 9}

    def _fake_liked(self: LikeRepository, viewer_id: int | None, post_ids: list[int]) -> set[int]:
        _ = self
        liked_calls.append((viewer_id, list(post_ids)))
        return {101}

    def _fake_saved(
        self: CollectionRepository, viewer_id: int | None, post_ids: list[int]
    ) -> set[int]:
        _ = self
        saved_calls.append((viewer_id, list(post_ids)))
        return {102, 103}

    monkeypatch.setattr(LikeRepository, "counts_by_post", _fake_counts)
    monkeypatch.setattr(LikeRepository, "liked_by_user", _fake_liked)
    monkeypatch.setattr(CollectionRepository, "saved_by_user", _fake_saved)

    entities_query = """
    query Entities($reps: [_Any!]!) {
      _entities(representations: $reps) {
        ... on Post {
          id
          likeCount
          isLikedByViewer
          isSavedByViewer
        }
      }
    }
    """
    reps = [
        {"__typename": "Post", "id": "101"},
        {"__typename": "Post", "id": "102"},
        {"__typename": "Post", "id": "103"},
    ]

    with TestClient(social_app) as client:
        res = client.post(
            "/graphql",
            json={"query": entities_query, "variables": {"reps": reps}},
            headers={"x-principal": sign_for_test(7)},
        )
        assert res.status_code == 200
        body = res.json()
        assert "errors" not in body
        assert body["data"]["_entities"] == [
            {"id": "101", "likeCount": 4, "isLikedByViewer": True, "isSavedByViewer": False},
            {"id": "102", "likeCount": 9, "isLikedByViewer": False, "isSavedByViewer": True},
            {"id": "103", "likeCount": 0, "isLikedByViewer": False, "isSavedByViewer": True},
        ]

    assert counts_calls == [[101, 102, 103]]
    assert liked_calls == [(7, [101, 102, 103])]
    assert saved_calls == [(7, [101, 102, 103])]


def test_discovery_worker_advisory_lock_and_snapshot_publication() -> None:
    """`refreshTrendingSnapshot` respects `pg_try_advisory_lock` and publishes snapshots."""
    fake_session = _FakeSession()
    fake_session.engagement_scores = [
        ScoredPost(
            post_id=501, dish_id=8, post_score=Decimal("3"), dish_score=Decimal("4"), tag_ids=()
        ),
        ScoredPost(
            post_id=502, dish_id=8, post_score=Decimal("2"), dish_score=Decimal("2"), tag_ids=()
        ),
    ]
    sf = _make_session_factory(fake_session)
    now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    # 1. Lock denied -> SKIPPED, no snapshot published.
    @contextmanager
    def _busy_lock(name: str) -> Iterator[bool]:
        assert name == JOB_NAME
        yield False

    class _BusyLock:
        def acquire(self, name: str) -> Any:
            return _busy_lock(name)

    skipped = run_refresh_trending_snapshot(sf, lock=_BusyLock(), now=now)
    assert skipped.status == JobStatus.SKIPPED
    assert skipped.processed == 0
    assert fake_session.trending_runs == []

    # 2. Real JobLock (executing pg_try_advisory_lock + pg_advisory_unlock) -> SUCCESS & published.
    fake_session.advisory_lock_granted = True
    published = run_refresh_trending_snapshot(sf, lock=JobLock(sf), now=now)
    assert published.status == JobStatus.SUCCESS
    assert published.processed == 3  # 2 posts + 1 dish
    assert len(fake_session.trending_runs) == 1
    assert any("pg_try_advisory_lock" in sql for sql, _ in fake_session.queries)
    assert any("pg_advisory_unlock" in sql for sql, _ in fake_session.queries)
    assert fake_session.committed >= 1
    assert fake_session.closed


def test_run_relay_and_run_consumers_one_tick_with_in_memory_stream() -> None:
    """`run_relay` and `run_consumers` process 1 tick cleanly via `InMemoryStreamTransport`."""
    transport = InMemoryStreamTransport()

    # Producer outbox row in fake session
    producer_session = _FakeSession()
    event_id = uuid4()
    occurred_at = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    producer_session.outbox_rows.append(
        {
            "id": event_id,
            "type": "PostLiked",
            "version": 1,
            "producer": "social",
            "occurred_at": occurred_at,
            "data": {"postId": "501", "likerId": "30", "authorId": "12", "liked": True},
            "published_at": None,
        }
    )

    rc_relay = run_relay_main(
        ["--once", "--batch-size", "10"],
        transport=transport,
        session_factory_override=_make_session_factory(producer_session),
    )
    assert rc_relay == 0
    assert producer_session.outbox_rows[0]["published_at"] is not None
    published = transport.messages_for("PostLiked")
    assert len(published) == 1
    assert published[0].id == event_id

    # Consumer reads 1 tick from InMemoryStreamTransport and persists notification idempotently.
    consumer_session = _FakeSession()
    rc_consumer = run_consumers_main(
        ["--service", "notification", "--once", "--batch-size", "10"],
        transport=transport,
        session_factory_override=_make_session_factory(consumer_session),
    )
    assert rc_consumer == 0
    assert len(consumer_session.notifications) == 1
    assert consumer_session.notifications[0].user_id == 12
    assert consumer_session.notifications[0].actor_id == 30
    assert consumer_session.notifications[0].post_id == 501
    assert transport.pending_ids("PostLiked", "notification") == set()

    # Second tick finds no new messages.
    rc_consumer_again = run_consumers_main(
        ["--service", "notification", "--once", "--batch-size", "10"],
        transport=transport,
        session_factory_override=_make_session_factory(consumer_session),
    )
    assert rc_consumer_again == 0
    assert len(consumer_session.notifications) == 1
