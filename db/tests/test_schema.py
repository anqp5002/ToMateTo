import hashlib
import json
import shutil
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from tomateto.services.content.dataaccess.models import Dish, MediaAsset, MediaCleanupJob, Post, PostImage, Restaurant
from tomateto.dataaccess.schema import metadata

from db.scripts.verify_schema import verify_schema


def test_schema_contract(engine: Engine) -> None:
    assert verify_schema(engine) == {
        "tables": 33,
        "columns": 214,
        "constraints": 135,
        "indexes": 90,
    }
    for cls in (Post, PostImage, MediaAsset, Dish, Restaurant, MediaCleanupJob):
        assert cls.__table__.metadata is metadata
    with engine.connect() as connection:
        flags = connection.execute(
            text(
                "SELECT condeferrable,condeferred FROM pg_constraint "
                "WHERE conname='uq_post_images_post_id_position'"
            )
        ).one()
        assert tuple(flags) == (True, False)
        predicate = connection.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname='uq_collections_one_default'")
        ).scalar_one()
        assert "UNIQUE" in predicate and "is_default = true" in predicate


def test_frozen_sql_fingerprint_matches_manifest() -> None:
    db_dir = Path(__file__).resolve().parents[1]
    manifest = json.loads((db_dir / "source_manifest.json").read_text(encoding="utf-8"))
    frozen = (db_dir / "migrations/versions/0001_initial_schema.sql").read_bytes()
    assert hashlib.sha256(frozen).hexdigest() == manifest["frozen_sql_sha256"]


def test_model_catalog_drift(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        assert compare_metadata(context, metadata) == []


def test_upgrade_downgrade_upgrade_uses_separate_database(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "tomateto_migration_" + uuid.uuid4().hex + "_test"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    temporary = create_engine(engine.url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        monkeypatch.setenv("DATABASE_URL", temporary.url.render_as_string(hide_password=False))
        root = Path(__file__).resolve().parents[1]
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "migrations"))
        command.upgrade(config, "head")
        assert verify_schema(temporary)["tables"] == 33
        command.downgrade(config, "base")
        assert inspect(temporary).get_table_names() == ["alembic_version"]
        with temporary.connect() as connection:
            assert (
                connection.execute(text("SELECT count(*) FROM alembic_version")).scalar_one() == 0
            )
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM pg_type t JOIN pg_namespace n "
                        "ON n.oid=t.typnamespace WHERE n.nspname='public' AND t.typtype='e'"
                    )
                ).scalar_one()
                == 0
            )
        command.upgrade(config, "head")
        assert verify_schema(temporary)["indexes"] == 90
    finally:
        temporary.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()


def test_roles_sql_isolates_schemas_on_empty_database(engine: Engine) -> None:
    db_dir = Path(__file__).resolve().parents[1]
    roles_sql = (db_dir / "roles.sql").read_text(encoding="utf-8")
    name = "tomateto_roles_" + uuid.uuid4().hex + "_test"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    target = create_engine(engine.url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        with target.begin() as connection:
            connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
            connection.exec_driver_sql(roles_sql)
            schemas = set(
                connection.execute(
                    text(
                        "SELECT schema_name FROM information_schema.schemata "
                        "WHERE schema_name IN "
                        "('identity','content','social','notification','discovery')"
                    )
                )
                .scalars()
                .all()
            )
            assert schemas == {"identity", "content", "social", "notification", "discovery"}
            roles = set(
                connection.execute(
                    text(
                        "SELECT rolname FROM pg_roles WHERE rolname IN "
                        "('svc_identity','svc_content','svc_social','svc_notification',"
                        "'svc_discovery')"
                    )
                )
                .scalars()
                .all()
            )
            assert roles == {
                "svc_identity",
                "svc_content",
                "svc_social",
                "svc_notification",
                "svc_discovery",
            }
            connection.exec_driver_sql(
                "CREATE TABLE content.posts (id BIGINT PRIMARY KEY, caption TEXT NOT NULL)"
            )
            connection.exec_driver_sql("INSERT INTO content.posts (id, caption) VALUES (1, 'ok')")

        social_url = engine.url.set(
            drivername="postgresql",
            username="svc_social",
            password="".join(["tomateto", "_svc_dev"]),
            database=name,
        ).render_as_string(hide_password=False)
        with psycopg.connect(social_url) as social_conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                social_conn.execute("SELECT * FROM content.posts")
            social_conn.rollback()
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                social_conn.execute("CREATE TABLE public.unauthorized_tbl (id INT)")
            social_conn.rollback()
            unaccented = social_conn.execute("SELECT public.unaccent('Phở')").fetchone()
            assert unaccented == ("Pho",)

        content_url = engine.url.set(
            drivername="postgresql",
            username="svc_content",
            password="".join(["tomateto", "_svc_dev"]),
            database=name,
        ).render_as_string(hide_password=False)
        with psycopg.connect(content_url) as content_conn:
            row = content_conn.execute("SELECT caption FROM content.posts WHERE id = 1").fetchone()
            assert row == ("ok",)
    finally:
        target.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()


def test_mau_alembic_env_records_version_in_service_schema(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_dir = Path(__file__).resolve().parents[1]
    roles_sql = (db_dir / "roles.sql").read_text(encoding="utf-8")
    mau_copy = tmp_path / "social_migrations"
    shutil.copytree(db_dir / "migrations/_mau", mau_copy)
    versions_dir = mau_copy / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    (versions_dir / "0001_social_probe.py").write_text(
        '"""probe"""\n'
        "from alembic import op\n"
        "import sqlalchemy as sa\n"
        'revision = "0001_social_probe"\n'
        "down_revision = None\n"
        "branch_labels = None\n"
        "depends_on = None\n"
        "def upgrade() -> None:\n"
        '    op.create_table("probe_tbl", sa.Column("id", sa.BigInteger(), primary_key=True))\n'
        "def downgrade() -> None:\n"
        '    op.drop_table("probe_tbl")\n',
        encoding="utf-8",
    )
    ini_path = mau_copy / "alembic.ini"
    ini_text = ini_path.read_text(encoding="utf-8")
    ini_path.write_text(
        ini_text.replace("service_schema = _mau", "service_schema = social"),
        encoding="utf-8",
    )

    name = "tomateto_mau_" + uuid.uuid4().hex + "_test"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    target = create_engine(engine.url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        with target.begin() as connection:
            connection.exec_driver_sql(roles_sql)

        monkeypatch.setenv("DATABASE_URL", target.url.render_as_string(hide_password=False))
        config = Config(str(ini_path))
        config.set_main_option("script_location", str(mau_copy))
        command.upgrade(config, "head")

        with target.connect() as connection:
            social_ver = connection.execute(
                text("SELECT version_num FROM social.alembic_version")
            ).scalar_one()
            assert social_ver == "0001_social_probe"
            public_alembic = connection.execute(
                text("SELECT to_regclass('public.alembic_version')")
            ).scalar_one()
            assert public_alembic is None
            probe_tbl = connection.execute(
                text("SELECT to_regclass('social.probe_tbl')")
            ).scalar_one()
            assert probe_tbl is not None
    finally:
        target.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()


def test_0002_backfills_read_models(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    name = "tomateto_backfill_" + uuid.uuid4().hex + "_test"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    target = create_engine(engine.url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        monkeypatch.setenv("DATABASE_URL", target.url.render_as_string(hide_password=False))
        root = Path(__file__).resolve().parents[1]
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "migrations"))
        command.upgrade(config, "e0c5233f8e90")

        avatar_id = uuid.uuid4()
        post_img_id = uuid.uuid4()
        with target.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO users (
                        id, email, email_normalized, password_hash, display_name,
                        public_profile_fields
                    ) VALUES (
                        1, 'u1@example.com', 'u1@example.com', 'hash', 'User 1',
                        ARRAY['displayName','avatarUrl']::text[]
                    )
                """)
            )
            connection.execute(
                text("""
                    INSERT INTO media_assets (
                        id, owner_id, purpose, state, provider, storage_key, url,
                        input_size_bytes, stored_size_bytes, mime_type, width, height,
                        expires_at, consumed_at
                    ) VALUES
                    (:avatar_id, 1, 'AVATAR', 'ATTACHED', 'local', 'av1', '/media/av1',
                     100, 80, 'image/png', 100, 100, now() + interval '1 day', now()),
                    (:post_img_id, 1, 'POST', 'ATTACHED', 'local', 'p1', '/media/p1',
                     100, 80, 'image/png', 100, 100, now() + interval '1 day', now())
                """),
                {"avatar_id": avatar_id, "post_img_id": post_img_id},
            )
            connection.execute(
                text("UPDATE users SET avatar_media_id = :avatar_id WHERE id = 1"),
                {"avatar_id": avatar_id},
            )
            connection.execute(
                text(
                    "INSERT INTO dishes (id, name, name_normalized) "
                    "VALUES (8, 'Bún bò', 'bun bo')"
                )
            )
            connection.execute(
                text("""
                    INSERT INTO restaurants (
                        id, name, name_normalized, address, latitude, longitude
                    ) VALUES (7, 'Quán A', 'quan a', '123 Cầu Giấy', 21.03, 105.79)
                """)
            )
            connection.execute(
                text("""
                    INSERT INTO posts (id, user_id, dish_id, restaurant_id, caption)
                    VALUES (501, 1, 8, 7, 'Bún bò Huế ngon')
                """)
            )
            connection.execute(
                text(
                    "INSERT INTO post_images (id, post_id, media_id, position) "
                    "VALUES (1, 501, :post_img_id, 0)"
                ),
                {"post_img_id": post_img_id},
            )
            connection.execute(
                text("INSERT INTO tags (id, name, name_normalized) VALUES (1, 'cay', 'cay')")
            )
            connection.execute(text("INSERT INTO post_tags (post_id, tag_id) VALUES (501, 1)"))
            connection.execute(text("INSERT INTO likes (user_id, post_id) VALUES (1, 501)"))
            connection.execute(
                text(
                    "INSERT INTO collections (id, user_id, name, name_normalized, is_default) "
                    "VALUES (1, 1, 'Đã lưu', 'da luu', true)"
                )
            )
            connection.execute(
                text("INSERT INTO collection_items (collection_id, post_id) VALUES (1, 501)")
            )

        command.upgrade(config, "0002_sprint_a")
        with target.connect() as connection:
            grant = (
                connection.execute(
                    text("SELECT user_id, purpose, is_public FROM profile_media_grants")
                )
                .mappings()
                .one()
            )
            assert dict(grant) == {"user_id": 1, "purpose": "AVATAR", "is_public": True}

            ap = (
                connection.execute(
                    text(
                        "SELECT post_id, author_id, dish_id, dish_name, first_image_url "
                        "FROM author_posts"
                    )
                )
                .mappings()
                .one()
            )
            assert dict(ap) == {
                "post_id": 501,
                "author_id": 1,
                "dish_id": 8,
                "dish_name": "Bún bò",
                "first_image_url": "/media/p1",
            }

            assert connection.execute(text("SELECT count(*) FROM rm_dishes")).scalar_one() == 1
            assert connection.execute(text("SELECT count(*) FROM rm_restaurants")).scalar_one() == 1

            doc = (
                connection.execute(
                    text(
                        "SELECT post_id, dish_name_normalized, caption_normalized, tags, "
                        "restaurant_name, first_image_url FROM search_documents"
                    )
                )
                .mappings()
                .one()
            )
            assert dict(doc) == {
                "post_id": 501,
                "dish_name_normalized": "bun bo",
                "caption_normalized": "bun bo hue ngon",
                "tags": ["cay"],
                "restaurant_name": "Quán A",
                "first_image_url": "/media/p1",
            }

            engagements = set(
                connection.execute(
                    text("SELECT post_id, actor_id, event_type FROM rm_engagement_events")
                ).all()
            )
            assert engagements == {(501, 1, "LIKE"), (501, 1, "SAVE")}
    finally:
        target.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()
