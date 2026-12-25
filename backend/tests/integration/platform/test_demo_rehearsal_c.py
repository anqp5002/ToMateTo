"""Sprint C integration tests for 5-schema demo seeding and backup/restore rehearsal."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from db.scripts.backup_restore_schema import SERVICE_SCHEMAS
from db.scripts.rehearse_demo_backup_restore import run_rehearsal
from db.seeds.seed_demo_cluster import ALL_SCHEMA_TABLES, seed_demo_cluster
from psycopg import sql
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url

from tests.conftest import _libpq_url, _skip_without_postgres, resolve_test_database_url

REPO_ROOT = Path(__file__).resolve().parents[4]
DB_DIR = REPO_ROOT / "db"
MIGRATIONS_DIR = DB_DIR / "migrations"
ROLES_SQL_PATH = DB_DIR / "roles.sql"
TEMP_SC_DB = "tomateto_sc_demo_test"


def _base_db_url() -> URL:
    raw = (
        os.environ.get("DATABASE_URL_TEST")
        or os.environ.get("DATABASE_URL")
        or resolve_test_database_url()
    )
    return make_url(raw)


def _create_temp_db(base_url: URL, db_name: str) -> Engine:
    admin_url = base_url.set(database="postgres")
    try:
        with psycopg.connect(_libpq_url(admin_url), autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {db}").format(db=sql.Identifier(db_name)))
            conn.execute(sql.SQL("CREATE DATABASE {db}").format(db=sql.Identifier(db_name)))
    except psycopg.OperationalError as exc:
        _skip_without_postgres(admin_url, exc)

    target_url = base_url.set(database=db_name).render_as_string(hide_password=False)
    return create_engine(target_url, pool_pre_ping=True, future=True)


def _drop_temp_db(base_url: URL, db_name: str) -> None:
    admin_url = base_url.set(database="postgres")
    try:
        with psycopg.connect(_libpq_url(admin_url), autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {db}").format(db=sql.Identifier(db_name)))
    except psycopg.OperationalError:
        return


@pytest.fixture()
def isolated_sc_engine() -> Iterator[Engine]:
    """Provision a clean temporary PostgreSQL database for Sprint C seed tests."""
    base_url = _base_db_url()
    engine = _create_temp_db(base_url, TEMP_SC_DB)
    try:
        roles_sql = ROLES_SQL_PATH.read_text(encoding="utf-8")
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
            conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
            conn.exec_driver_sql(roles_sql)
        db_url = engine.url.render_as_string(hide_password=False)
        for service in SERVICE_SCHEMAS:
            svc_dir = MIGRATIONS_DIR / service
            cfg = Config(str(svc_dir / "alembic.ini"))
            cfg.set_main_option("script_location", str(svc_dir))
            cfg.set_main_option("sqlalchemy.url", db_url)
            command.upgrade(cfg, "head")
        yield engine
    finally:
        engine.dispose()
        _drop_temp_db(base_url, TEMP_SC_DB)


def test_seed_demo_cluster_idempotent_and_sequences(
    isolated_sc_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seeding twice is idempotent, populates all 5 schemas, and syncs BIGINT IDENTITY."""
    media_root = tmp_path / "media"
    first_counts = seed_demo_cluster(isolated_sc_engine, reset=False, media_root=media_root)
    second_counts = seed_demo_cluster(isolated_sc_engine, reset=False)

    assert first_counts == second_counts
    for schema in SERVICE_SCHEMAS:
        assert set(first_counts[schema].keys()) == set(ALL_SCHEMA_TABLES[schema])
        for table, count in first_counts[schema].items():
            assert count >= 1, f"Expected >= 1 row in {schema}.{table}"

    sample_png = media_root / "demo" / "post_001.png"
    assert sample_png.is_file()
    assert sample_png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    # Verify BIGINT IDENTITY sequences advance cleanly without PK collisions.
    with isolated_sc_engine.connect() as conn:
        trans = conn.begin()
        try:
            new_user_id = conn.execute(
                text(
                    "INSERT INTO identity.users "
                    "(email, email_normalized, password_hash, display_name) "
                    "VALUES ('probe@tomateto.demo', 'probe@tomateto.demo', 'hash', 'Probe') "
                    "RETURNING id"
                )
            ).scalar_one()
            assert int(new_user_id) > first_counts["identity"]["users"]

            new_dish_id = conn.execute(
                text(
                    "INSERT INTO content.dishes (name, name_normalized, is_seed) "
                    "VALUES ('Probe Dish', 'probe dish', false) RETURNING id"
                )
            ).scalar_one()
            assert int(new_dish_id) > first_counts["content"]["dishes"]

            new_col_id = conn.execute(
                text(
                    "INSERT INTO social.collections (user_id, name, name_normalized, is_default) "
                    "VALUES (1, 'Probe Collection', 'probe collection', false) RETURNING id"
                )
            ).scalar_one()
            assert int(new_col_id) > first_counts["social"]["collections"]

            new_notif_id = conn.execute(
                text(
                    "INSERT INTO notification.notifications (user_id, actor_id, type) "
                    "VALUES (1, 2, 'FOLLOW') RETURNING id"
                )
            ).scalar_one()
            assert int(new_notif_id) > first_counts["notification"]["notifications"]

            new_chat_id = conn.execute(
                text("INSERT INTO discovery.chat_sessions (user_id) VALUES (1) RETURNING id")
            ).scalar_one()
            assert int(new_chat_id) > first_counts["discovery"]["chat_sessions"]
        finally:
            trans.rollback()

    # Verify reset=True safety guard.
    monkeypatch.delenv("ALLOW_TEST_DATABASE_RESET", raising=False)
    with pytest.raises(RuntimeError, match="ALLOW_TEST_DATABASE_RESET=1"):
        seed_demo_cluster(isolated_sc_engine, reset=True)

    monkeypatch.setenv("ALLOW_TEST_DATABASE_RESET", "1")
    reset_counts = seed_demo_cluster(isolated_sc_engine, reset=True)
    assert reset_counts == first_counts


def test_run_rehearsal_end_to_end_under_600s(tmp_path: Path) -> None:
    """Rehearsal creates temp DB, seeds, backs up, restores content, preserves social, drops DB."""
    base_url = _base_db_url()
    admin_url = base_url.set(database="postgres")
    try:
        with psycopg.connect(_libpq_url(admin_url), autocommit=True) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError as exc:
        _skip_without_postgres(admin_url, exc)

    work_dir = tmp_path / "rehearsal"
    result = run_rehearsal(
        base_url.render_as_string(hide_password=False),
        work_dir=work_dir,
        max_seconds=600.0,
    )

    assert result["status"] == "ok"
    assert result["timings"]["total_s"] < 600.0
    assert result["sentinel_preserved"] is True
    assert result["content_restored_counts"] == result["content_backup_counts"]
    assert result["seed_probe_dish_id"] > 0
    assert result["restore_probe_dish_id"] > 0

    for schema in SERVICE_SCHEMAS:
        assert (work_dir / f"{schema}.json").is_file()

    # Confirm temporary rehearsal DB was dropped cleanly.
    with psycopg.connect(_libpq_url(admin_url), autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (result["database"],),
        ).fetchone()
        assert exists is None
