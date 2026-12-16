"""Account-flow fixtures on the shared Alembic test schema."""

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session


@pytest.fixture
def account_connection(session: Session) -> Connection:
    connection = session.connection()
    # Explicit fixture IDs do not advance the sequence, which survives rollbacks.
    connection.execute(
        text(
            "SELECT setval(pg_get_serial_sequence('users', 'id'), "
            "GREATEST((SELECT MAX(id) FROM users), "
            "pg_sequence_last_value(pg_get_serial_sequence('users', 'id')::regclass)))"
        )
    )
    return connection
