"""Sprint B schema isolation, migration, data-migration, and backup/restore tests."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from db.migrations.discovery import grant_runtime
from db.scripts.backup_restore_schema import backup_schema, restore_schema, validate_schema
from db.scripts.migrate_public_to_schemas import SERVICE_SCHEMAS, migrate_all
from psycopg import sql
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url

from tests.conftest import _libpq_url, _skip_without_postgres, resolve_test_database_url

REPO_ROOT = Path(__file__).resolve().parents[4]
DB_DIR = REPO_ROOT / "db"
MIGRATIONS_DIR = DB_DIR / "migrations"
ROLES_SQL_PATH = DB_DIR / "roles.sql"

TEMP_SB_DB = "tomateto_sb_db_test"

EXPECTED_SERVICE_TABLES: dict[str, set[str]] = {
    "identity": {
        "users",
        "password_resets",
        "revoked_tokens",
        "outbox",
        "processed_events",
        "pending_registrations",
        "refresh_sessions",
    },
    "content": {
        "media_assets",
        "dishes",
        "restaurants",
        "tags",
        "posts",
        "post_images",
        "post_tags",
        "media_cleanup_jobs",
        "profile_media_grants",
        "outbox",
        "processed_events",
    },
    "social": {
        "likes",
        "follows",
        "collections",
        "collection_items",
        "reports",
        "user_blocks",
        "author_posts",
        "outbox",
        "processed_events",
    },
    "notification": {"user_devices", "notifications", "outbox", "processed_events"},
    "discovery": {
        "chat_sessions",
        "chat_messages",
        "trending_runs",
        "trending_post_snapshots",
        "trending_dish_snapshots",
        "trending_tag_snapshots",
        "rm_dishes",
        "rm_restaurants",
        "search_documents",
        "rm_engagement_events",
        "outbox",
        "processed_events",
    },
}

EXPECTED_INTRA_FKS: dict[str, set[str]] = {
    "identity": {
        "fk_password_resets_user_id",
        "fk_revoked_tokens_user_id",
        "fk_refresh_sessions_user_id_users",
    },
    "content": {
        "fk_posts_dish_id",
        "fk_posts_restaurant_id",
        "fk_post_images_post_id",
        "fk_post_images_media_id",
        "fk_post_tags_post_id",
        "fk_post_tags_tag_id",
        "fk_media_cleanup_jobs_media_id",
    },
    "social": {"fk_collection_items_collection_id"},
    "notification": set(),
    "discovery": {
        "fk_chat_messages_session_id",
        "fk_chat_messages_reply_to_id",
        "fk_trending_post_snapshots_run_id",
        "fk_trending_dish_snapshots_run_id",
        "fk_trending_tag_snapshots_run_id",
    },
}

IDENTITY_TABLES: tuple[tuple[str, str], ...] = (
    ("identity", "users"),
    ("identity", "password_resets"),
    ("content", "dishes"),
    ("content", "restaurants"),
    ("content", "tags"),
    ("content", "posts"),
    ("content", "post_images"),
    ("content", "media_cleanup_jobs"),
    ("social", "collections"),
    ("social", "reports"),
    ("notification", "user_devices"),
    ("notification", "notifications"),
    ("discovery", "chat_sessions"),
    ("discovery", "chat_messages"),
    ("discovery", "trending_runs"),
)


def _base_db_url() -> URL:
    raw = (
        os.environ.get("DATABASE_URL_TEST")
        or os.environ.get("DATABASE_URL")
        or resolve_test_database_url()
    )
    return make_url(raw)


def _service_alembic_config(
    service: str,
    *,
    db_url: str | None = None,
    stdout: io.StringIO | None = None,
) -> Config:
    svc_dir = MIGRATIONS_DIR / service
    cfg = Config(str(svc_dir / "alembic.ini"), stdout=stdout or io.StringIO())
    cfg.set_main_option("script_location", str(svc_dir))
    if db_url is not None:
        cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _create_temp_db(base_url: URL, db_name: str) -> Engine:
    admin_url = base_url.set(database="postgres")
    try:
        with psycopg.connect(_libpq_url(admin_url), autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
            conn.execute(f'CREATE DATABASE "{db_name}"')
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
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
    except psycopg.OperationalError:
        return


@pytest.fixture()
def isolated_sb_engine() -> Iterator[Engine]:
    """Provision a clean temporary PostgreSQL database `tomateto_sb_db_test`."""
    base_url = _base_db_url()
    engine = _create_temp_db(base_url, TEMP_SB_DB)
    try:
        yield engine
    finally:
        engine.dispose()
        _drop_temp_db(base_url, TEMP_SB_DB)


def _prepare_roles_and_extensions(engine: Engine) -> None:
    roles_sql = ROLES_SQL_PATH.read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
        conn.exec_driver_sql(roles_sql)


def _load_revision_module(service: str) -> Any:
    rev_path = MIGRATIONS_DIR / service / "versions" / f"0001_{service}_schema.py"
    spec = importlib.util.spec_from_file_location(f"rev_{service}", rev_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Offline / structural tests (always run even without Docker Postgres)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("service", SERVICE_SCHEMAS)
def test_migration_chain_layout_and_offline_ddl(service: str) -> None:
    """Verify each service has an independent Alembic chain and valid offline DDL."""
    svc_dir = MIGRATIONS_DIR / service
    assert (svc_dir / "alembic.ini").is_file()
    assert (svc_dir / "env.py").is_file()
    assert (svc_dir / "script.py.mako").is_file()
    rev_file = svc_dir / "versions" / f"0001_{service}_schema.py"
    assert rev_file.is_file()

    ini_text = (svc_dir / "alembic.ini").read_text(encoding="utf-8")
    assert f"service_schema = {service}" in ini_text

    env_text = (svc_dir / "env.py").read_text(encoding="utf-8")
    assert "version_table_schema=schema" in env_text
    assert "search_path={schema},public,pg_catalog" in env_text

    rev_mod = _load_revision_module(service)
    assert rev_mod.revision == f"0001_{service}_schema"
    assert rev_mod.down_revision is None

    buf = io.StringIO()
    cfg = _service_alembic_config(
        service,
        db_url="postgresql+psycopg://offline:offline@localhost:5432/offline",
        stdout=buf,
    )
    with contextlib.redirect_stdout(buf):
        command.upgrade(cfg, "head", sql=True)
    ddl = buf.getvalue()

    created_tables = set(re.findall(r"CREATE TABLE (\w+) \(", ddl))
    assert created_tables == EXPECTED_SERVICE_TABLES[service]
    assert f"CREATE TABLE {service}.alembic_version" in ddl

    fk_names = set(re.findall(r"CONSTRAINT (fk_\w+) FOREIGN KEY", ddl))
    assert fk_names == EXPECTED_INTRA_FKS[service]

    # Cross-service target tables must never appear in REFERENCES clauses.
    foreign_tables = set().union(
        *(tbls for svc, tbls in EXPECTED_SERVICE_TABLES.items() if svc != service)
    ) - {"outbox", "processed_events"}
    referenced = set(re.findall(r"REFERENCES (\w+) \(", ddl))
    assert referenced.isdisjoint(foreign_tables)

    # Verify downgrade script emits DROP TABLE for every created table.
    down_buf = io.StringIO()
    down_cfg = _service_alembic_config(
        service,
        db_url="postgresql+psycopg://offline:offline@localhost:5432/offline",
        stdout=down_buf,
    )
    with contextlib.redirect_stdout(down_buf):
        command.downgrade(down_cfg, "head:base", sql=True)
    down_ddl = down_buf.getvalue()
    dropped_tables = set(re.findall(r"DROP TABLE (\w+);", down_ddl))
    assert dropped_tables == EXPECTED_SERVICE_TABLES[service]


def test_total_tables_and_fk_counts_match_architecture_plan() -> None:
    """Verify exact 43 schema tables and 16 intra-service FKs across all 5 services."""
    total_tables = sum(len(tbls) for tbls in EXPECTED_SERVICE_TABLES.values())
    total_fks = sum(len(fks) for fks in EXPECTED_INTRA_FKS.values())
    assert total_tables == 43  # 27 base + 6 read models + 5*outbox + 5*processed_events
    assert total_fks == 16
    assert len(IDENTITY_TABLES) == 15


def test_backup_restore_schema_rejects_invalid_schema(tmp_path: Path) -> None:
    """`validate_schema` rejects `public` or unknown schema names."""
    with pytest.raises(ValueError, match="Unsupported service schema"):
        validate_schema("public")
    with pytest.raises(ValueError, match="Unsupported service schema"):
        backup_schema("postgresql://localhost/unused", "public", tmp_path / "out.json")
    with pytest.raises(ValueError, match="Unsupported service schema"):
        restore_schema("postgresql://localhost/unused", "_mau", tmp_path / "in.json")


# ---------------------------------------------------------------------------
# Live PostgreSQL integration tests (run on tomateto_sb_db_test)
# ---------------------------------------------------------------------------


def test_internal_request_before_graphql_uses_service_database(
    isolated_sb_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first internal call must not cache the test DB or the public schema."""
    from fastapi import FastAPI, Request

    from tomateto.services.content import internal_api as content_api
    from tomateto.services.discovery import internal_api as discovery_api
    from tomateto.services.social import internal_api as social_api

    monkeypatch.setenv("DATABASE_URL", isolated_sb_engine.url.render_as_string(hide_password=False))
    with isolated_sb_engine.begin() as conn:
        for name in ("content", "discovery", "social"):
            conn.exec_driver_sql(f"CREATE SCHEMA {name}")
            monkeypatch.setenv(f"{name.upper()}_DB_SCHEMA", name)
    for name in ("content", "discovery", "social"):
        app = FastAPI()
        if name == "social":
            request = Request({"type": "http", "app": app})
            factory = social_api._resolve_session_factory(request)
        elif name == "content":
            factory = content_api._resolve_session_factory(app)
        else:
            factory = discovery_api._resolve_session_factory(app)
        try:
            with factory() as session:
                assert session.scalar(text("SELECT current_schema()")) == name
                assert session.scalar(text("SELECT current_database()")) == TEMP_SB_DB
        finally:
            getattr(app.state, f"{name}_engine").dispose()


@pytest.mark.parametrize("order", [("content", "discovery"), ("discovery", "content")])
def test_trigram_index_bootstrap(isolated_sb_engine: Engine, order: tuple[str, str]) -> None:
    """#87: use only the common init script, without installing test extensions."""
    with isolated_sb_engine.begin() as conn:
        conn.exec_driver_sql(ROLES_SQL_PATH.read_text(encoding="utf-8"))
        assert conn.scalar(text("SELECT to_regclass('content.dishes')")) is None
        assert conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname='pg_trgm'")) == 1
    url = isolated_sb_engine.url.render_as_string(hide_password=False)
    for name in order:
        command.upgrade(_service_alembic_config(name, db_url=url), "head")
    with isolated_sb_engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('content.ix_dishes_name_search')"))


def test_five_alembic_upgrades_and_role_isolation(isolated_sb_engine: Engine) -> None:
    """5 independent `alembic upgrade head` runs isolate tables & enforce role permissions."""
    _prepare_roles_and_extensions(isolated_sb_engine)
    db_url = isolated_sb_engine.url.render_as_string(hide_password=False)

    for service in SERVICE_SCHEMAS:
        cfg = _service_alembic_config(service, db_url=db_url)
        command.upgrade(cfg, "head")

    with isolated_sb_engine.connect() as conn:
        public_alembic = conn.execute(
            text("SELECT to_regclass('public.alembic_version')")
        ).scalar_one()
        assert public_alembic is None
        raw_conn = conn.connection.driver_connection

        for service in SERVICE_SCHEMAS:
            ver_sql = (
                sql.SQL("SELECT version_num FROM {tbl}")
                .format(tbl=sql.Identifier(service, "alembic_version"))
                .as_string(raw_conn)
            )
            ver = conn.execute(text(ver_sql)).scalar_one()
            heads = {
                "identity": "0002_identity_sessions",
                "discovery": "0002_discovery_seeds",
            }
            assert ver == heads.get(service, f"0001_{service}_schema")

            tables = set(
                conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :schema AND table_type = 'BASE TABLE'"
                    ),
                    {"schema": service},
                )
                .scalars()
                .all()
            ) - {"alembic_version"}
            assert tables == EXPECTED_SERVICE_TABLES[service]

        # Confirm zero cross-schema foreign keys exist in pg_constraint.
        cross_fks = conn.execute(
            text(
                "SELECT count(*) FROM pg_constraint c "
                "JOIN pg_class src ON src.oid = c.conrelid "
                "JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace "
                "JOIN pg_class dst ON dst.oid = c.confrelid "
                "JOIN pg_namespace dst_ns ON dst_ns.oid = dst.relnamespace "
                "WHERE c.contype = 'f' "
                "AND src_ns.nspname IN ('identity','content','social','notification','discovery') "
                "AND src_ns.nspname <> dst_ns.nspname"
            )
        ).scalar_one()
        assert cross_fks == 0

        # Confirm all 16 intra-service FKs exist.
        intra_fks = conn.execute(
            text(
                "SELECT count(*) FROM pg_constraint c "
                "JOIN pg_class src ON src.oid = c.conrelid "
                "JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace "
                "JOIN pg_class dst ON dst.oid = c.confrelid "
                "JOIN pg_namespace dst_ns ON dst_ns.oid = dst.relnamespace "
                "WHERE c.contype = 'f' "
                "AND src_ns.nspname IN ('identity','content','social','notification','discovery') "
                "AND src_ns.nspname = dst_ns.nspname"
            )
        ).scalar_one()
        assert intra_fks == 16

    # Role permission check: svc_social cannot read content.posts or identity.users.
    social_url = isolated_sb_engine.url.set(
        drivername="postgresql",
        username="svc_social",
        password="".join(["tomateto", "_svc_dev"]),
    ).render_as_string(hide_password=False)
    with psycopg.connect(social_url) as social_conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            social_conn.execute("SELECT 1 FROM content.posts")
        social_conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            social_conn.execute("SELECT 1 FROM identity.users")
        social_conn.rollback()
        assert social_conn.execute("SELECT count(*) FROM social.likes").fetchone() == (0,)

    discovery_url = isolated_sb_engine.url.set(
        drivername="postgresql",
        username="svc_discovery",
        password="".join(["tomateto", "_svc_dev"]),
    ).render_as_string(hide_password=False)
    with psycopg.connect(discovery_url, autocommit=True) as discovery_conn:
        assert discovery_conn.execute("SELECT count(*) FROM discovery.rm_dishes").fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            discovery_conn.execute("SELECT 1 FROM content.dishes")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            discovery_conn.execute("SELECT 1 FROM identity.users")

    # Verify clean downgrade -> base -> upgrade -> head for all 5 services.
    for service in SERVICE_SCHEMAS:
        cfg = _service_alembic_config(service, db_url=db_url)
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")


def test_discovery_runtime_removes_stale_grants(
    isolated_sb_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare_roles_and_extensions(isolated_sb_engine)
    url = isolated_sb_engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    with isolated_sb_engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE discovery.probe (id int)")
        conn.exec_driver_sql(
            "GRANT USAGE, CREATE ON SCHEMA identity, content, social, notification TO svc_discovery"
        )

    grant_runtime.main()
    grant_runtime.main()
    with isolated_sb_engine.begin() as conn:
        assert conn.scalar(
            text("SELECT has_table_privilege('svc_discovery', 'discovery.probe', 'SELECT')")
        )
        assert not conn.scalar(
            text(
                "SELECT bool_or(has_schema_privilege('svc_discovery', oid, 'USAGE, CREATE')) "
                "FROM pg_namespace WHERE nspname IN ('identity','content','social','notification')"
            )
        )
        # Privileges inherited via PUBLIC cannot be fixed by revoking a direct grant.
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA social TO PUBLIC")

    with pytest.raises(RuntimeError, match="social"):
        grant_runtime.main()


def _seed_public_and_upgrade(engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """Migrate `public` to head, seed sample data across all 25+8 tables, and upgrade schemas."""
    db_url = engine.url.render_as_string(hide_password=False)
    public_cfg = Config(str(DB_DIR / "alembic.ini"))
    public_cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    public_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(public_cfg, "head")

    _prepare_roles_and_extensions(engine)
    for service in SERVICE_SCHEMAS:
        command.upgrade(_service_alembic_config(service, db_url=db_url), "head")

    avatar_id = uuid.uuid4()
    post_img_id = uuid.uuid4()
    jti = uuid.uuid4()
    now = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO public.users "
                "(id, email, email_normalized, password_hash, display_name, public_profile_fields) "
                "VALUES "
                "(10, 'u10@example.invalid', 'u10@example.invalid', 'hash10', 'User 10', "
                "ARRAY['displayName','avatarUrl']::text[]), "
                "(11, 'u11@example.invalid', 'u11@example.invalid', 'hash11', 'User 11', "
                "ARRAY['displayName']::text[])"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.password_resets "
                "(id, user_id, otp_hash, created_at, otp_expires_at) "
                "VALUES (20, 10, 'otp-hash', :now, :exp)"
            ),
            {"now": now, "exp": now + timedelta(minutes=10)},
        )
        conn.execute(
            text(
                "INSERT INTO public.revoked_tokens (jti, user_id, expires_at) "
                "VALUES (:jti, 10, :exp)"
            ),
            {"jti": jti, "exp": now + timedelta(days=1)},
        )
        conn.execute(
            text(
                "INSERT INTO public.user_devices (id, user_id, push_token, platform) "
                "VALUES (30, 10, 'push-tok-30', 'android')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.media_assets "
                "(id, owner_id, purpose, state, provider, storage_key, url, "
                "input_size_bytes, stored_size_bytes, mime_type, width, height, "
                "created_at, expires_at, consumed_at) "
                "VALUES "
                "(:av, 10, 'AVATAR', 'ATTACHED', 'local', 'k-av', '/media/av', "
                "100, 80, 'image/png', 100, 100, :now, :exp, :now), "
                "(:pi, 10, 'POST', 'ATTACHED', 'local', 'k-pi', '/media/pi', "
                "200, 150, 'image/jpeg', 200, 200, :now, :exp, :now)"
            ),
            {"av": avatar_id, "pi": post_img_id, "now": now, "exp": now + timedelta(days=1)},
        )
        conn.execute(
            text("UPDATE public.users SET avatar_media_id = :av WHERE id = 10"),
            {"av": avatar_id},
        )
        conn.execute(
            text(
                "INSERT INTO public.dishes (id, name, name_normalized) "
                "VALUES (40, 'Bún bò Huế', 'bun bo hue')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.restaurants "
                "(id, name, name_normalized, address, latitude, longitude) "
                "VALUES (50, 'Quán Ngon', 'quan ngon', '123 Cầu Giấy', 21.03, 105.79)"
            )
        )
        conn.execute(
            text("INSERT INTO public.tags (id, name, name_normalized) VALUES (60, 'cay', 'cay')")
        )
        conn.execute(
            text(
                "INSERT INTO public.posts (id, user_id, dish_id, restaurant_id, caption) "
                "VALUES (70, 10, 40, 50, 'Ngon tuyệt')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.post_images (id, post_id, media_id, position) "
                "VALUES (80, 70, :pi, 0)"
            ),
            {"pi": post_img_id},
        )
        conn.execute(text("INSERT INTO public.post_tags (post_id, tag_id) VALUES (70, 60)"))
        conn.execute(
            text("INSERT INTO public.media_cleanup_jobs (id, media_id) " "VALUES (90, :av)"),
            {"av": avatar_id},
        )
        conn.execute(text("INSERT INTO public.likes (user_id, post_id) VALUES (11, 70)"))
        conn.execute(text("INSERT INTO public.follows (follower_id, followee_id) VALUES (11, 10)"))
        conn.execute(
            text(
                "INSERT INTO public.collections (id, user_id, name, name_normalized, is_default) "
                "VALUES (100, 11, 'Đã lưu', 'da luu', true)"
            )
        )
        conn.execute(
            text("INSERT INTO public.collection_items (collection_id, post_id) VALUES (100, 70)")
        )
        conn.execute(
            text(
                "INSERT INTO public.reports "
                "(id, reporter_id, post_id, original_post_id, reason, evidence_snapshot) "
                "VALUES (110, 11, 70, 70, 'spam', '{\"caption\": \"Ngon tuyệt\"}'::jsonb)"
            )
        )
        conn.execute(
            text("INSERT INTO public.user_blocks (blocker_id, blocked_id) VALUES (10, 11)")
        )
        conn.execute(
            text(
                "INSERT INTO public.notifications (id, user_id, actor_id, post_id, type) "
                "VALUES (120, 10, 11, 70, 'LIKE')"
            )
        )
        conn.execute(text("INSERT INTO public.chat_sessions (id, user_id) VALUES (130, 10)"))
        conn.execute(
            text(
                "INSERT INTO public.chat_messages "
                "(id, session_id, reply_to_id, role, content, status, processing_version) "
                "VALUES (140, 130, NULL, 'user', 'Gợi ý món', 'OK', 0), "
                "(141, 130, 140, 'assistant', 'Bún bò Huế', 'OK', 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.trending_runs (id, window_start, window_end, formula_version) "
                "VALUES (150, :start, :end, 'v1')"
            ),
            {"start": now - timedelta(days=7), "end": now},
        )
        conn.execute(
            text(
                "INSERT INTO public.trending_post_snapshots (run_id, post_id, score) "
                "VALUES (150, 70, 12.5)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.trending_dish_snapshots (run_id, dish_id, score) "
                "VALUES (150, 40, 9.0)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.trending_tag_snapshots (run_id, tag_id, score) "
                "VALUES (150, 60, 4.0)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.profile_media_grants (media_id, user_id, purpose, is_public) "
                "VALUES (:av, 10, 'AVATAR', true)"
            ),
            {"av": avatar_id},
        )
        conn.execute(
            text(
                "INSERT INTO public.author_posts "
                "(post_id, author_id, dish_id, dish_name, caption, first_image_url, created_at) "
                "VALUES (70, 10, 40, 'Bún bò Huế', 'Ngon tuyệt', '/media/pi', :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO public.rm_dishes (id, name, name_normalized) "
                "VALUES (40, 'Bún bò Huế', 'bun bo hue')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.rm_restaurants (id, name, name_normalized, address) "
                "VALUES (50, 'Quán Ngon', 'quan ngon', '123 Cầu Giấy')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.search_documents "
                "(post_id, author_id, dish_id, dish_name, dish_name_normalized, "
                "caption, caption_normalized, tags, restaurant_id, restaurant_name, created_at) "
                "VALUES (70, 10, 40, 'Bún bò Huế', 'bun bo hue', "
                "'Ngon tuyệt', 'ngon tuyet', ARRAY['cay']::text[], 50, 'Quán Ngon', :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO public.rm_engagement_events (post_id, actor_id, event_type) "
                "VALUES (70, 11, 'LIKE')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO public.outbox (id, type, producer, data) "
                "VALUES (:ev_id, 'PostLiked', 'social', '{\"postId\":\"70\"}'::jsonb)"
            ),
            {"ev_id": uuid.uuid4()},
        )
        conn.execute(
            text(
                "INSERT INTO public.processed_events (consumer, event_id) "
                "VALUES ('notification.push', :ev_id)"
            ),
            {"ev_id": uuid.uuid4()},
        )

    return avatar_id, post_img_id


def test_discovery_pool_keeps_schema_and_seed_without_posts(isolated_sb_engine: Engine) -> None:
    from tomateto.service_kit.run_relay import build_schema_session_factory

    _seed_public_and_upgrade(isolated_sb_engine)
    with isolated_sb_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO public.dishes (name, name_normalized, is_seed) "
                "VALUES ('Mì', 'mi', true)"
            )
        )
    migrate_all(isolated_sb_engine)
    engine, factory = build_schema_session_factory(
        database_url=isolated_sb_engine.url.render_as_string(hide_password=False),
        schema="discovery",
    )
    try:
        for _ in range(2):
            with factory() as session:
                assert session.scalar(text("SELECT current_schema()")) == "discovery"
                assert session.scalar(text("SELECT name FROM rm_dishes WHERE is_seed")) == "Mì"
                session.rollback()
    finally:
        engine.dispose()


def test_migrate_public_to_schemas_preserves_counts_and_sequences(
    isolated_sb_engine: Engine,
) -> None:
    """`migrate_all` copies all tables accurately and syncs BIGINT IDENTITY sequences."""
    _seed_public_and_upgrade(isolated_sb_engine)

    summary = migrate_all(isolated_sb_engine)
    assert set(summary.keys()) == set(SERVICE_SCHEMAS)

    with isolated_sb_engine.connect() as conn:
        raw_conn = conn.connection.driver_connection
        for service, tables in EXPECTED_SERVICE_TABLES.items():
            for table in tables:
                target_sql = (
                    sql.SQL("SELECT count(*) FROM {tbl}")
                    .format(tbl=sql.Identifier(service, table))
                    .as_string(raw_conn)
                )
                target_count = conn.execute(text(target_sql)).scalar_one()
                if table == "outbox":
                    public_count = conn.execute(
                        text("SELECT count(*) FROM public.outbox WHERE producer = :svc"),
                        {"svc": service},
                    ).scalar_one()
                elif table == "processed_events":
                    public_count = conn.execute(
                        text(
                            "SELECT count(*) FROM public.processed_events "
                            "WHERE consumer = :svc OR consumer LIKE :prefix"
                        ),
                        {"svc": service, "prefix": f"{service}.%"},
                    ).scalar_one()
                else:
                    pub_sql = (
                        sql.SQL("SELECT count(*) FROM {tbl}")
                        .format(tbl=sql.Identifier("public", table))
                        .as_string(raw_conn)
                    )
                    public_count = conn.execute(text(pub_sql)).scalar_one()
                assert target_count == public_count, f"Mismatch on {service}.{table}"
                assert summary[service][table] == target_count

    # Insert new rows WITHOUT explicit id into BIGINT IDENTITY tables (no UniqueViolation).
    now = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
    with isolated_sb_engine.begin() as conn:
        new_user_id = conn.execute(
            text(
                "INSERT INTO identity.users "
                "(email, email_normalized, password_hash, display_name) "
                "VALUES ('new@example.invalid', 'new@example.invalid', 'hash', 'New User') "
                "RETURNING id"
            )
        ).scalar_one()
        assert new_user_id > 11

        new_reset_id = conn.execute(
            text(
                "INSERT INTO identity.password_resets "
                "(user_id, otp_hash, created_at, otp_expires_at) "
                "VALUES (:uid, 'otp2', :now, :exp) RETURNING id"
            ),
            {"uid": new_user_id, "now": now, "exp": now + timedelta(minutes=10)},
        ).scalar_one()
        assert new_reset_id > 20

        new_dish_id = conn.execute(
            text(
                "INSERT INTO content.dishes (name, name_normalized) "
                "VALUES ('Phở gà', 'pho ga') RETURNING id"
            )
        ).scalar_one()
        assert new_dish_id > 40

        new_rest_id = conn.execute(
            text(
                "INSERT INTO content.restaurants (name, name_normalized) "
                "VALUES ('Quán Mới', 'quan moi') RETURNING id"
            )
        ).scalar_one()
        assert new_rest_id > 50

        new_tag_id = conn.execute(
            text(
                "INSERT INTO content.tags (name, name_normalized) "
                "VALUES ('ngot', 'ngot') RETURNING id"
            )
        ).scalar_one()
        assert new_tag_id > 60

        new_post_id = conn.execute(
            text(
                "INSERT INTO content.posts (user_id, dish_id, caption) "
                "VALUES (:uid, :did, 'Bài mới') RETURNING id"
            ),
            {"uid": new_user_id, "did": new_dish_id},
        ).scalar_one()
        assert new_post_id > 70

        new_media_id = uuid.uuid4()
        conn.execute(
            text(
                "INSERT INTO content.media_assets "
                "(id, owner_id, purpose, state, provider, storage_key, url, "
                "input_size_bytes, stored_size_bytes, mime_type, width, height, "
                "created_at, expires_at) "
                "VALUES (:mid, :uid, 'POST', 'PENDING', 'local', 'k-new', '/media/new', "
                "100, 80, 'image/png', 100, 100, :now, :exp)"
            ),
            {"mid": new_media_id, "uid": new_user_id, "now": now, "exp": now + timedelta(days=1)},
        )
        new_pi_id = conn.execute(
            text(
                "INSERT INTO content.post_images (post_id, media_id, position) "
                "VALUES (:pid, :mid, 0) RETURNING id"
            ),
            {"pid": new_post_id, "mid": new_media_id},
        ).scalar_one()
        assert new_pi_id > 80

        new_mcj_id = conn.execute(
            text("INSERT INTO content.media_cleanup_jobs (media_id) " "VALUES (:mid) RETURNING id"),
            {"mid": new_media_id},
        ).scalar_one()
        assert new_mcj_id > 90

        new_col_id = conn.execute(
            text(
                "INSERT INTO social.collections (user_id, name, name_normalized) "
                "VALUES (:uid, 'Yêu thích', 'yeu thich') RETURNING id"
            ),
            {"uid": new_user_id},
        ).scalar_one()
        assert new_col_id > 100

        new_rep_id = conn.execute(
            text(
                "INSERT INTO social.reports "
                "(reporter_id, post_id, original_post_id, reason, evidence_snapshot) "
                "VALUES (:uid, :pid, :pid, 'khac', '{}'::jsonb) RETURNING id"
            ),
            {"uid": new_user_id, "pid": new_post_id},
        ).scalar_one()
        assert new_rep_id > 110

        new_dev_id = conn.execute(
            text(
                "INSERT INTO notification.user_devices (user_id, push_token, platform) "
                "VALUES (:uid, 'push-new', 'web') RETURNING id"
            ),
            {"uid": new_user_id},
        ).scalar_one()
        assert new_dev_id > 30

        new_noti_id = conn.execute(
            text(
                "INSERT INTO notification.notifications (user_id, actor_id, post_id, type) "
                "VALUES (:uid, 10, :pid, 'SAVE') RETURNING id"
            ),
            {"uid": new_user_id, "pid": new_post_id},
        ).scalar_one()
        assert new_noti_id > 120

        new_sess_id = conn.execute(
            text("INSERT INTO discovery.chat_sessions (user_id) VALUES (:uid) RETURNING id"),
            {"uid": new_user_id},
        ).scalar_one()
        assert new_sess_id > 130

        new_msg_id = conn.execute(
            text(
                "INSERT INTO discovery.chat_messages "
                "(session_id, role, content, status, processing_version) "
                "VALUES (:sid, 'user', 'Hỏi tiếp', 'OK', 0) RETURNING id"
            ),
            {"sid": new_sess_id},
        ).scalar_one()
        assert new_msg_id > 141

        new_run_id = conn.execute(
            text(
                "INSERT INTO discovery.trending_runs (window_start, window_end, formula_version) "
                "VALUES (:start, :end, 'v2') RETURNING id"
            ),
            {"start": now - timedelta(days=7), "end": now},
        ).scalar_one()
        assert new_run_id > 150


def test_backup_and_restore_content_leaves_social_intact(
    isolated_sb_engine: Engine,
    tmp_path: Path,
) -> None:
    """Restoring `content` from backup recovers `content` without altering `social`."""
    _seed_public_and_upgrade(isolated_sb_engine)
    migrate_all(isolated_sb_engine)

    backup_file = tmp_path / "content_backup.json"
    backup_summary = backup_schema(isolated_sb_engine, "content", backup_file)
    assert backup_summary["schema"] == "content"
    assert backup_file.is_file()

    # Mutate `content` (delete post_images/post_tags/posts, update dish, add extra dish)
    # AND mutate `social` (insert new like and new collection).
    with isolated_sb_engine.begin() as conn:
        conn.execute(text("DELETE FROM content.post_images WHERE post_id = 70"))
        conn.execute(text("DELETE FROM content.post_tags WHERE post_id = 70"))
        conn.execute(text("DELETE FROM content.posts WHERE id = 70"))
        conn.execute(
            text(
                "UPDATE content.dishes SET name = 'Đã bị sửa', name_normalized = 'da bi sua' "
                "WHERE id = 40"
            )
        )
        conn.execute(
            text(
                "INSERT INTO content.dishes (name, name_normalized) "
                "VALUES ('Món tạm thời', 'mon tam thoi')"
            )
        )

        conn.execute(text("INSERT INTO social.likes (user_id, post_id) VALUES (10, 70)"))
        conn.execute(
            text(
                "INSERT INTO social.collections (user_id, name, name_normalized) "
                "VALUES (10, 'Bộ giữ nguyên', 'bo giu nguyen')"
            )
        )

    restore_summary = restore_schema(isolated_sb_engine, "content", backup_file)
    assert restore_summary["schema"] == "content"
    assert restore_summary["row_counts"]["posts"] == 1
    assert restore_summary["row_counts"]["dishes"] == 1

    with isolated_sb_engine.connect() as conn:
        # `content` is restored to its pre-backup state.
        dish_name = conn.execute(text("SELECT name FROM content.dishes WHERE id = 40")).scalar_one()
        assert dish_name == "Bún bò Huế"
        assert conn.execute(text("SELECT count(*) FROM content.dishes")).scalar_one() == 1
        assert (
            conn.execute(text("SELECT caption FROM content.posts WHERE id = 70")).scalar_one()
            == "Ngon tuyệt"
        )
        assert conn.execute(text("SELECT count(*) FROM content.post_images")).scalar_one() == 1

        # `social` keeps all post-backup changes untouched.
        assert conn.execute(text("SELECT count(*) FROM social.likes")).scalar_one() == 2
        assert (
            conn.execute(
                text("SELECT name FROM social.collections WHERE name = 'Bộ giữ nguyên'")
            ).scalar_one()
            == "Bộ giữ nguyên"
        )

    # Sequence state for `content` was restored too, so new inserts get id > 40.
    with isolated_sb_engine.begin() as conn:
        next_dish_id = conn.execute(
            text(
                "INSERT INTO content.dishes (name, name_normalized) "
                "VALUES ('Bánh mì', 'banh mi') RETURNING id"
            )
        ).scalar_one()
        assert next_dish_id > 40
