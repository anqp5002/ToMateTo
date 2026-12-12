"""Alembic (`0002`) test fixtures for Discovery integration tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from db.connection import make_engine, s8_test_database_url
from db.testing import _alembic_config
from sqlalchemy import Connection, Engine, insert, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from tests.conftest import ensure_database, resolve_test_database_url

from tomateto.dataaccess.schema import dishes, metadata, users


def _sync_identity_sequences(connection: Connection) -> None:
    """Sync users and dishes serial sequences to at least their current MAX(id)."""
    statements = (
        (
            "SELECT setval(pg_get_serial_sequence('users', 'id'), "
            "COALESCE((SELECT MAX(id) FROM users), 1))"
        ),
        (
            "SELECT setval(pg_get_serial_sequence('dishes', 'id'), "
            "COALESCE((SELECT MAX(id) FROM dishes), 1))"
        ),
    )
    for statement in statements:
        connection.execute(text(statement))


def _alembic_test_url() -> str:
    raw = resolve_test_database_url()
    parsed = make_url(raw)
    name = parsed.database or ""
    if name.endswith("_test"):
        return s8_test_database_url()
    alembic_name = name if name.endswith("_s8_test") else f"{name}_s8_test"
    return parsed.set(database=alembic_name).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """Session-scoped PostgreSQL engine migrated to Alembic head (`0002`)."""
    url = _alembic_test_url()
    ensure_database(url)
    command.upgrade(_alembic_config(url), "head")
    instance = make_engine(url)
    with instance.begin() as connection:
        _sync_identity_sequences(connection)
    try:
        yield instance
    finally:
        instance.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Provide Alembic-migrated session with identity sequences synced past seeded IDs."""
    with engine.connect() as connection:
        outer = connection.begin()
        value = Session(bind=connection, join_transaction_mode="create_savepoint")
        value.execute(users.update().values(avatar_media_id=None, cover_media_id=None))
        value.execute(text("DELETE FROM chat_messages WHERE role = 'assistant'"))
        for table in reversed(metadata.sorted_tables):
            value.execute(table.delete())
        value.execute(
            insert(users),
            [
                {
                    "id": i,
                    "email": f"u{i}@example.invalid",
                    "email_normalized": f"u{i}@example.invalid",
                    "password_hash": "fixture-only",
                    "display_name": f"User {i}",
                }
                for i in range(1, 5)
            ],
        )
        value.execute(insert(dishes).values(id=1, name="Phở bò", name_normalized="pho bo"))
        _sync_identity_sequences(connection)
        try:
            yield value
        finally:
            value.close()
            outer.rollback()
            with engine.begin() as sync_connection:
                _sync_identity_sequences(sync_connection)
