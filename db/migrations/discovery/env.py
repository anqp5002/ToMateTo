"""Alembic env for the `discovery` service schema (Phụ lục D)."""

import os
import re

from alembic import context
from db.connection import database_url
from sqlalchemy import MetaData, create_engine, inspect, pool
from sqlalchemy.schema import CreateSchema

_VALID_SCHEMA = re.compile(r"^[a-z][a-z0-9_]*$")
target_metadata: MetaData | None = None


def _service_schema() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    raw = (
        x_args.get("schema")
        or os.environ.get("SERVICE_SCHEMA")
        or context.config.get_main_option("service_schema")
        or ""
    ).strip()
    if not raw or raw in {"_mau", "public"} or not _VALID_SCHEMA.match(raw):
        raise RuntimeError(
            "Phải cấu hình service_schema hợp lệ (khác '_mau' và 'public'), "
            "ví dụ trong alembic.ini, SERVICE_SCHEMA hoặc `-x schema=<service>`."
        )
    return raw


def _migration_url() -> str:
    configured = (context.config.get_main_option("sqlalchemy.url") or "").strip()
    if configured and "driver://" not in configured and not configured.startswith("placeholder"):
        return configured
    return database_url()


def run_migrations() -> None:
    """Run online or offline Alembic migrations in the `discovery` schema."""
    schema = _service_schema()
    url = _migration_url()

    if context.is_offline_mode():
        context.configure(
            url=url,
            target_metadata=target_metadata,
            version_table_schema=schema,
            literal_binds=True,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args={"options": f"-c timezone=UTC -c search_path={schema},public,pg_catalog"},
    )
    try:
        with engine.begin() as connection:
            # A standalone compose deployment may start on an empty database.
            # A restricted service role uses the schema provisioned by db/roles.sql.
            if not inspect(connection).has_schema(schema):
                connection.execute(CreateSchema(schema))
            connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
            connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                version_table_schema=schema,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
