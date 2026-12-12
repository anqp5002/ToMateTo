"""Mẫu Alembic env theo schema riêng của từng service (Phụ lục D)."""

import os
import re

from alembic import context
from db.connection import database_url
from sqlalchemy import MetaData, create_engine, pool

_VALID_SCHEMA = re.compile(r"^[a-z][a-z0-9_]*$")
# Khi copy sang db/migrations/<service>/, gán MetaData của riêng service đó nếu cần autogenerate.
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
        with engine.connect() as connection:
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
