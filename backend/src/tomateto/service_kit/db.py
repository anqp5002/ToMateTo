"""Sync SQLAlchemy 2.0 + psycopg engine and session factory."""

from __future__ import annotations

import os
import re

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_TEST_DATABASE_URL = (
    "postgresql+psycopg://tomateto:change_me_dev_only@localhost:5433/tomateto_test"
)


def resolve_database_url(url: str | None = None) -> str:
    """Ưu tiên tham số, rồi `DATABASE_URL_TEST`, rồi giá trị dev mặc định."""
    return url or os.environ.get("DATABASE_URL_TEST") or DEFAULT_TEST_DATABASE_URL


def make_engine(url: str | None = None, *, schema: str | None = None) -> Engine:
    """Tạo engine sync; chưa kết nối cho tới lần dùng đầu tiên."""
    # PostgreSQL startup options survive rollbacks when a pooled connection is
    # returned after a read. SET inside the first transaction does not.
    options: dict[str, str] = {}
    if schema is not None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")
        options["options"] = f"-c search_path={schema},public,pg_catalog"
    return create_engine(
        resolve_database_url(url), pool_pre_ping=True, future=True, connect_args=options
    )


def session_factory(engine: Engine) -> sessionmaker[Session]:
    """Nhà máy `Session` không hết hạn đối tượng sau commit."""
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
