"""Shared sync connection factory. Repositories never commit caller transactions."""

import os

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+psycopg://tomateto:change_me_dev_only@localhost:5433/tomateto_test"
)


def database_url() -> str:
    value = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_URL_TEST")
    if not value:
        value = DEFAULT_TEST_DATABASE_URL
    url = make_url(value)
    if url.drivername != "postgresql+psycopg":
        raise ValueError("Use postgresql+psycopg (sync Psycopg 3)")
    return value


def s8_test_database_url() -> str:
    url = make_url(database_url())
    name = url.database or ""
    if not name.endswith("_test"):
        raise RuntimeError("Test database name must end with _test")
    if not name.endswith("_s8_test"):
        name = f"{name[:-5]}_s8_test"
    return url.set(database=name).render_as_string(hide_password=False)


def ensure_database(url: str) -> None:
    target = make_url(url)
    name = target.database or ""
    if not name:
        raise ValueError("Target database name is required")
    admin = create_engine(database_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            ).scalar_one_or_none()
            if exists is None:
                quoted = name.replace('"', '""')
                connection.exec_driver_sql(f'CREATE DATABASE "{quoted}"')
    finally:
        admin.dispose()


def make_engine(url: str | None = None) -> Engine:
    return create_engine(
        url or database_url(),
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC -c search_path=public,pg_catalog"},
    )


def require_test_reset() -> None:
    name = make_url(database_url()).database or ""
    if not name.endswith("_test") or os.environ.get("ALLOW_TEST_DATABASE_RESET") != "1":
        raise RuntimeError("Reset needs a *_test database and ALLOW_TEST_DATABASE_RESET=1")
