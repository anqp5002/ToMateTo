"""One sync SQLAlchemy/Psycopg migration environment; URL comes from the caller."""

from alembic import context
from db.connection import database_url
from sqlalchemy import create_engine, pool
from tomateto.dataaccess.schema import metadata


def _migration_url() -> str:
    configured = (context.config.get_main_option("sqlalchemy.url") or "").strip()
    if configured and "driver://" not in configured and not configured.startswith("placeholder"):
        return configured
    return database_url()


def run_migrations() -> None:
    url = _migration_url()
    if context.is_offline_mode():
        context.configure(
            url=url,
            target_metadata=metadata,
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
        connect_args={"options": "-c timezone=UTC -c search_path=public,pg_catalog"},
    )
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=metadata,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
