"""Fixture dùng riêng cho bộ test `tests/dataaccess/content/` (bọc quanh `conftest.py` chung)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

import pytest
from app.domain.base import Base
from app.domain.content import (  # noqa: F401
    Dish,
    MediaAsset,
    MediaCleanupJob,
    Post,
    PostImage,
    Restaurant,
)
from app.domain.content.records import MediaAssetRecord
from app.domain.identity.password_reset import PasswordReset  # noqa: F401
from app.domain.identity.revoked_token import RevokedToken  # noqa: F401
from app.domain.identity.user import User
from app.domain.identity.user_device import UserDevice  # noqa: F401
from app.domain.social.collection import Collection  # noqa: F401
from app.domain.social.collection_item import CollectionItem  # noqa: F401
from app.domain.social.follow import Follow  # noqa: F401
from app.domain.social.like import Like  # noqa: F401
from app.domain.social.notification import Notification  # noqa: F401
from app.domain.social.report import Report  # noqa: F401
from app.domain.social.user_block import UserBlock  # noqa: F401
from sqlalchemy import Engine, Table, insert, text
from sqlalchemy.orm import Session


@pytest.fixture(scope="session")
def engine(db_engine: Engine) -> Engine:
    """Alias `db_engine` cho các test concurrency cần mở nhiều Session độc lập."""
    return db_engine


@pytest.fixture()
def session(db_session: Session) -> Iterator[Session]:
    """Chuẩn bị dữ liệu nền (users 1..4, dish 1) trong transaction của `db_session`."""
    users = cast(Table, User.__table__)
    dishes = cast(Table, Dish.__table__)
    db_session.execute(users.update().values(avatar_media_id=None, cover_media_id=None))
    db_session.execute(text("DELETE FROM chat_messages WHERE role = 'assistant'"))
    for table in reversed(Base.metadata.sorted_tables):
        db_session.execute(table.delete())
    db_session.execute(
        insert(users),
        [
            {
                "id": i,
                "email": f"u{i}@example.invalid",
                "email_normalized": f"u{i}@example.invalid",
                "password_hash": "fixture-only",
                "display_name": f"User {i}",
            }
            for i in range(1, 5)
        ],
    )
    db_session.execute(insert(dishes).values(id=1, name="Phở bò", name_normalized="pho bo"))
    yield db_session


def asset_record(
    *,
    owner_id: int = 1,
    purpose: str = "POST",
    state: str = "PENDING",
    consumed_at: datetime | None = None,
) -> MediaAssetRecord:
    """Tạo `MediaAssetRecord` detached với ID/storage_key duy nhất cho mỗi lần gọi."""
    now = datetime(2030, 1, 1, tzinfo=UTC)
    return MediaAssetRecord(
        id=uuid4(),
        owner_id=owner_id,
        purpose=purpose,
        state=state,
        provider="fixture",
        storage_key=str(uuid4()),
        url="/private/fixture",
        input_size_bytes=100,
        stored_size_bytes=80,
        mime_type="image/png",
        width=1,
        height=1,
        created_at=now - timedelta(hours=1),
        expires_at=now + timedelta(hours=1),
        consumed_at=consumed_at,
        deleted_at=None,
    )
