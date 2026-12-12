"""HTTP/GraphQL integration against PostgreSQL, with a verifier injected only in tests."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import media_assets, posts, user_blocks, users
from tomateto.main import app
from tomateto.service_kit.errors import AuthorizationError as IdentityAuthorizationError
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.principal import ContentPrincipal as MediaPrincipal
from tomateto.service_kit.principal import Principal
from tomateto.services.content.business.contracts import ContentWritePolicy
from tomateto.services.content.business.media_service import MediaService
from tomateto.services.content.dataaccess.media_upload_repo import MediaUploadRepository
from tomateto.services.content.domain.records import MediaAssetRecord
from tomateto.services.content.integration.media_storage import LocalMediaStorage


class Verifier:
    def verify_session(self, raw_token: str) -> Principal:
        if raw_token not in {"test-a", "test-b"}:
            raise IdentityAuthorizationError("Invalid session", code="UNAUTHENTICATED")
        return Principal(1 if raw_token == "test-a" else 2, uuid4(), 0)  # noqa: S105


class FrozenClock:
    def now(self) -> datetime:
        return datetime(2030, 1, 1, tzinfo=UTC)


@pytest.fixture
def client(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    connection = session.connection()
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("OTP_PEPPER", "test-pepper")
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    monkeypatch.setattr(
        "tomateto.bootstrap.graphql_runtime.build_identity_service", lambda *args: Verifier()
    )
    with TestClient(app) as value:
        app.state.graphql_session_factory = lambda: Session(
            bind=connection, join_transaction_mode="create_savepoint"
        )
        app.state.content_clock = FrozenClock()
        yield value


def png(width: int = 20, height: int = 10) -> bytes:
    target = BytesIO()
    Image.new("RGB", (width, height), "red").save(target, format="PNG")
    return target.getvalue()


def create(client: TestClient, name: str = "Phở bò", **extra: object) -> dict[str, object]:
    response = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={
            "query": """mutation($input:CreatePostInput!){createPost(input:$input){id dishName
          caption images{id url position} author{id displayName} createdAt}}""",
            "variables": {"input": {"dishName": name, **extra}},
        },
    )
    return response.json()  # type: ignore[no-any-return]


def test_upload_and_create_are_atomic(client: TestClient, session: Session) -> None:
    result = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "POST"},
        files={"file": ("ignored.txt", png(2000, 1000))},
    )
    assert result.status_code == 201
    upload = result.json()
    assert (upload["width"], upload["height"]) == (1600, 800)
    assert upload["expiresAt"].startswith("2030-01-02")
    assert client.get(upload["url"]).status_code == 404  # PENDING is owner-only
    before = session.scalar(select(func.count()).select_from(posts))
    invalid = create(
        client,
        images=[
            {"uploadId": upload["uploadId"], "position": 0},
            {"uploadId": "00000000-0000-0000-0000-000000000001", "position": 1},
        ],
    )
    assert invalid["errors"]
    assert session.scalar(select(func.count()).select_from(posts)) == before
    state = session.scalar(
        select(media_assets.c.state).where(media_assets.c.id == UUID(upload["uploadId"]))
    )
    assert state == "PENDING"
    valid = create(client, images=[{"uploadId": upload["uploadId"], "position": 0}])
    assert "errors" not in valid
    assert client.get(upload["url"]).status_code == 200
    assert client.get(upload["url"]).headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize(
    ("content", "code"),
    [(b"not-image", 400), (b"x" * (10 * 1024 * 1024 + 1), 413)],
    ids=["not-image", "too-large"],
)
def test_upload_rejects_invalid_bytes(client: TestClient, content: bytes, code: int) -> None:
    response = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "POST"},
        files={"file": ("photo.png", content)},
    )
    assert response.status_code == code
    assert response.headers["x-request-id"]


def test_upload_http_contract(client: TestClient) -> None:
    assert client.post("/media/uploads").status_code == 401
    assert client.post("/media/uploads", headers={"Authorization": "Bearer bad"}).status_code == 401
    assert (
        client.post(
            "/media/uploads", headers={"Authorization": "Bearer test-a"}, json={}
        ).status_code
        == 415
    )
    assert (
        client.post(
            "/media/uploads",
            headers={"Authorization": "Bearer test-a"},
            files={"file": ("a.png", png())},
        ).status_code
        == 400
    )


def test_graphql_feed_cursor_and_public_privacy(client: TestClient, session: Session) -> None:
    for i in range(12):
        assert "errors" not in create(client, f"Món {i}")
    operation = """query($page:PageInput){feed(mode:LATEST,page:$page){edges{cursor node{
       id dishName author{id displayName avatarUrl} isLikedByViewer}}
       pageInfo{endCursor hasNextPage}}}"""
    first = client.post("/graphql", json={"query": operation}).json()["data"]["feed"]
    assert len(first["edges"]) == 10
    assert first["pageInfo"]["hasNextPage"]
    assert first["edges"][0]["node"]["author"]["displayName"] is None
    assert first["edges"][0]["node"]["isLikedByViewer"] is None
    second = client.post(
        "/graphql",
        json={"query": operation, "variables": {"page": {"after": first["pageInfo"]["endCursor"]}}},
    ).json()["data"]["feed"]
    assert len(second["edges"]) == 2
    assert not (
        {e["node"]["id"] for e in first["edges"]} & {e["node"]["id"] for e in second["edges"]}
    )
    for page in [{"first": 0}, {"after": "broken"}]:
        error = client.post(
            "/graphql", json={"query": operation, "variables": {"page": page}}
        ).json()["errors"][0]
        assert error["extensions"]["code"] == "VALIDATION_FAILED"
    limited = client.post(
        "/graphql", json={"query": operation, "variables": {"page": {"first": 100}}}
    ).json()["data"]["feed"]
    assert len(limited["edges"]) == 12
    post_id = first["edges"][0]["node"]["id"]
    session.execute(user_blocks.insert().values(blocker_id=1, blocked_id=2))
    result = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-b"},
        json={"query": f'{{post(id:"{post_id}"){{id}}}}'},
    ).json()
    assert result["errors"][0]["extensions"]["code"] == "NOT_AVAILABLE"
    session.execute(update(posts).values(is_hidden=True))
    assert client.post("/graphql", json={"query": operation}).json()["data"]["feed"]["edges"] == []
    assert session.scalar(select(func.count()).select_from(users)) == 4


def test_create_rejects_guest_and_empty_dish(client: TestClient) -> None:
    operation = 'mutation{createPost(input:{dishName:"Phở"}){id}}'
    guest = client.post("/graphql", json={"query": operation}).json()
    assert guest["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    assert create(client, " ")["errors"]


def test_default_verifier_rejects_tokens(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = session.connection()
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("OTP_PEPPER", "test-pepper")
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    with TestClient(app) as client:
        app.state.graphql_session_factory = lambda: Session(
            bind=connection, join_transaction_mode="create_savepoint"
        )
        response = client.post(
            "/graphql",
            headers={"Authorization": "Bearer test-a"},
            json={"query": "{feed(mode:LATEST){edges{node{id}}}}"},
        ).json()
        assert response["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"


def test_old_avatar_url_checks_current_visibility(client: TestClient, session: Session) -> None:
    from tomateto.service_kit.events import Event
    from tomateto.service_kit.testing import InMemoryBus
    from tomateto.services.content.consumers import register_consumers

    uploaded = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "AVATAR"},
        files={"file": ("a.png", png())},
    ).json()
    asset_id = UUID(uploaded["uploadId"])
    session.execute(
        update(media_assets)
        .where(media_assets.c.id == asset_id)
        .values(state="ATTACHED", consumed_at=FrozenClock().now())
    )
    bus = InMemoryBus()
    register_consumers(bus)
    bus.deliver(
        session,
        Event(
            id=uuid4(),
            type="UserProfileUpdated",
            version=1,
            occurred_at=FrozenClock().now(),
            producer="identity",
            data={
                "userId": "1",
                "displayName": "User 1",
                "avatarMediaId": str(asset_id),
                "coverMediaId": None,
                "avatarUrl": uploaded["url"],
                "publicProfileFields": ["avatarUrl"],
            },
        ),
    )
    assert client.get(uploaded["url"]).status_code == 200
    bus.deliver(
        session,
        Event(
            id=uuid4(),
            type="UserProfileUpdated",
            version=1,
            occurred_at=FrozenClock().now() + timedelta(seconds=1),
            producer="identity",
            data={
                "userId": "1",
                "displayName": "User 1",
                "avatarMediaId": str(asset_id),
                "coverMediaId": None,
                "avatarUrl": uploaded["url"],
                "publicProfileFields": [],
            },
        ),
    )
    assert client.get(uploaded["url"]).status_code == 404


def test_storage_failure_preserves_other_flows(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: LocalMediaStorage, key: str, content: bytes) -> None:
        raise OSError("fixture storage outage")

    monkeypatch.setattr(LocalMediaStorage, "store", fail)
    response = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "POST"},
        files={"file": ("a.png", png())},
    )
    assert response.status_code == 503
    assert "fixture" not in response.text
    assert "errors" not in create(client)


def image_bytes(fmt: str, width: int, height: int, *, orientation: int | None = None) -> bytes:
    target = BytesIO()
    image = Image.new("RGB", (width, height), "blue")
    if orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(target, format=fmt, exif=exif.tobytes())
    else:
        image.save(target, format=fmt)
    return target.getvalue()


def test_upload_compensates_disk_when_db_write_fails(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_db(self: MediaUploadRepository, upload: object) -> object:
        raise RuntimeError("db outage")

    monkeypatch.setattr(MediaUploadRepository, "create", fail_db)
    with pytest.raises(RuntimeError, match="db outage"):
        client.post(
            "/media/uploads",
            headers={"Authorization": "Bearer test-a"},
            data={"purpose": "POST"},
            files={"file": ("a.png", png())},
        )
    assert list(tmp_path.iterdir()) == []


def test_cursor_cross_viewer_rejected(client: TestClient) -> None:
    for i in range(3):
        assert "errors" not in create(client, f"Bún {i}")
    query = """query($page:PageInput){feed(mode:LATEST,page:$page){
      edges{node{id}} pageInfo{endCursor hasNextPage}}}"""
    first = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={"query": query, "variables": {"page": {"first": 1}}},
    ).json()["data"]["feed"]
    cursor_a = first["pageInfo"]["endCursor"]
    assert cursor_a
    for headers in [{"Authorization": "Bearer test-b"}, {}]:
        response = client.post(
            "/graphql",
            headers=headers,
            json={"query": query, "variables": {"page": {"after": cursor_a}}},
        ).json()
        error = response["errors"][0]
        assert error["extensions"]["code"] == "VALIDATION_FAILED"
        assert error["extensions"]["fieldErrors"][0]["code"] == "CURSOR_INVALID"


def test_create_post_rollbacks_on_consume_failure(client: TestClient, session: Session) -> None:
    def upload_as(token: str, purpose: str) -> str:
        res = client.post(
            "/media/uploads",
            headers={"Authorization": f"Bearer {token}"},
            data={"purpose": purpose},
            files={"file": ("a.png", png())},
        )
        assert res.status_code == 201
        return str(res.json()["uploadId"])

    valid_a = upload_as("test-a", "POST")
    other_owner = upload_as("test-b", "POST")
    wrong_purpose = upload_as("test-a", "AVATAR")
    expired = upload_as("test-a", "POST")
    session.execute(
        update(media_assets)
        .where(media_assets.c.id == UUID(expired))
        .values(
            created_at=datetime(2029, 12, 30, tzinfo=UTC),
            expires_at=datetime(2029, 12, 31, tzinfo=UTC),
        )
    )
    before = session.scalar(select(func.count()).select_from(posts))
    for bad_id in (other_owner, wrong_purpose, expired):
        res = create(
            client,
            images=[
                {"uploadId": valid_a, "position": 0},
                {"uploadId": bad_id, "position": 1},
            ],
        )
        assert res["errors"]
        assert session.scalar(select(func.count()).select_from(posts)) == before
        state = session.scalar(
            select(media_assets.c.state).where(media_assets.c.id == UUID(valid_a))
        )
        assert state == "PENDING"


def test_create_rejects_combining_marks_dish_name(client: TestClient) -> None:
    res: Any = create(client, "\u0301")
    error = res["errors"][0]
    assert error["extensions"]["code"] == "VALIDATION_FAILED"
    assert error["extensions"]["fieldErrors"][0]["field"] == "dishName"
    assert error["extensions"]["fieldErrors"][0]["code"] == "REQUIRED_FIELD"


def test_upload_jpeg_webp_and_exif_orientation(client: TestClient) -> None:
    cases = [
        ("photo.jpg", image_bytes("JPEG", 2400, 1200), (1600, 800)),
        ("photo.webp", image_bytes("WEBP", 1000, 2000), (800, 1600)),
        ("rotated.jpg", image_bytes("JPEG", 1200, 800, orientation=6), (800, 1200)),
    ]
    for filename, payload, expected in cases:
        res = client.post(
            "/media/uploads",
            headers={"Authorization": "Bearer test-a"},
            data={"purpose": "POST"},
            files={"file": (filename, payload)},
        )
        assert res.status_code == 201
        body = res.json()
        assert (body["width"], body["height"]) == expected


@pytest.mark.parametrize(
    ("purpose", "expired", "expected"),
    [("AVATAR", False, "IMAGE_PURPOSE"), ("POST", True, "IMAGE_EXPIRED")],
)
def test_upload_rejection_uses_source_detail_code(
    client: TestClient, session: Session, purpose: str, expired: bool, expected: str
) -> None:
    uploaded = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": purpose},
        files={"file": ("a.png", png())},
    ).json()
    if expired:
        session.execute(
            update(media_assets)
            .where(media_assets.c.id == UUID(uploaded["uploadId"]))
            .values(
                created_at=FrozenClock().now() - timedelta(days=2),
                expires_at=FrozenClock().now() - timedelta(hours=1),
            )
        )
    rejected: Any = create(client, images=[{"uploadId": uploaded["uploadId"], "position": 0}])
    error = rejected["errors"][0]
    assert error["extensions"]["code"] == "VALIDATION_FAILED"
    assert error["extensions"]["fieldErrors"][0]["code"] == expected
    assert error["extensions"]["fieldErrors"][0]["message"]


def test_configured_upload_guard_returns_429(client: TestClient) -> None:
    def guard(owner: int) -> None:
        assert owner == 1
        raise DomainError("RATE_LIMITED")

    app.state.upload_guard = guard
    try:
        response = client.post(
            "/media/uploads",
            headers={"Authorization": "Bearer test-a"},
            data={"purpose": "POST"},
            files={"file": ("a.png", png())},
        )
    finally:
        app.state.upload_guard = None
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"


def test_failed_compensation_logs_asset_and_preserves_original_error(
    session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class Storage:
        def store(self, key: str, content: bytes) -> None:
            pass

        def remove(self, key: str) -> None:
            raise OSError("fixture provider secret")

    def fail(self: MediaUploadRepository, upload: MediaAssetRecord) -> MediaAssetRecord:
        raise RuntimeError("fixture metadata failure")

    monkeypatch.setattr(MediaUploadRepository, "create", fail)
    service = MediaService(session, Storage(), ContentWritePolicy(), FrozenClock())
    with pytest.raises(RuntimeError, match="fixture metadata failure"):
        service.upload(MediaPrincipal(1, "fixture", 0), "POST", png())
    assert any(
        record.message == "media_upload_compensation_failed" and getattr(record, "media_id", None)
        for record in caplog.records
    )
    assert "fixture provider secret" not in caplog.text
