"""One sync SQLAlchemy/Psycopg migration environment; URL comes from the caller."""

from alembic import context
from db.connection import database_url
from db.schema import metadata as target_metadata
from sqlalchemy import create_engine, pool


def _resolve_url() -> str:
    configured = (context.config.get_main_option("sqlalchemy.url") or "").strip()
    if configured and not configured.startswith("driver://") and "${" not in configured:
        return configured
    return database_url()


def run_migrations() -> None:
    if context.is_offline_mode():
        context.configure(
            url=_resolve_url(),
            target_metadata=target_metadata,
            literal_binds=True,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(
        _resolve_url(),
        poolclass=pool.NullPool,
        connect_args={"options": "-c timezone=UTC -c search_path=public,pg_catalog"},
    )
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
