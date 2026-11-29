"""Kiểm conftest: Alembic migration dựng đủ 25 bảng và dữ liệu test bị rollback."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
EXPECTED_TABLES: Final[frozenset[str]] = frozenset(
    {
        "users",
        "password_resets",
        "revoked_tokens",
        "user_devices",
        "media_assets",
        "dishes",
        "restaurants",
        "tags",
        "posts",
        "post_images",
        "post_tags",
        "likes",
        "follows",
        "collections",
        "collection_items",
        "reports",
        "notifications",
        "chat_sessions",
        "chat_messages",
        "trending_runs",
        "trending_post_snapshots",
        "trending_dish_snapshots",
        "trending_tag_snapshots",
        "media_cleanup_jobs",
        "user_blocks",
    }
)
ROLLBACK_PROBE_EMAIL = "rollback-probe@example.invalid"


def test_alembic_version_tai_head(db_connection: Connection) -> None:
    cfg = Config(str(REPO_ROOT / "db" / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "db" / "migrations"))
    expected_head = ScriptDirectory.from_config(cfg).get_current_head()

    version = db_connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()

    assert expected_head is not None
    assert version == expected_head


def test_schema_co_du_bang(db_connection: Connection) -> None:
    rows = set(
        db_connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        ).scalars()
    )

    assert "alembic_version" in rows
    assert EXPECTED_TABLES <= rows
    assert len(EXPECTED_TABLES) == 25


def test_01_ghi_du_lieu_trong_test(db_session: Session) -> None:
    connection = db_session.connection()
    user_id = insert_user(connection, email=ROLLBACK_PROBE_EMAIL)
    post_id = insert_post(connection, user_id=user_id, caption="bài kiểm rollback")

    db_session.commit()

    count = db_session.execute(
        text("SELECT count(*) FROM posts WHERE id = :id"), {"id": post_id}
    ).scalar_one()
    assert count == 1


def test_02_du_lieu_test_truoc_da_bi_rollback(db_session: Session) -> None:
    users = db_session.execute(
        text("SELECT count(*) FROM users WHERE email_normalized = :email"),
        {"email": ROLLBACK_PROBE_EMAIL},
    ).scalar_one()
    posts = db_session.execute(
        text("SELECT count(*) FROM posts WHERE caption = :caption"),
        {"caption": "bài kiểm rollback"},
    ).scalar_one()

    assert users == 0
    assert posts == 0
