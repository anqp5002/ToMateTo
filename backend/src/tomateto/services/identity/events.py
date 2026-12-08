"""Sprint A Identity outbox adapter, replaced by service_kit at integration."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Integer, MetaData, Table, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Session

outbox = Table(
    "outbox",
    MetaData(),
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("type", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("producer", Text, nullable=False),
    Column("data", JSONB, nullable=False),
    schema="identity",
)

PublishIdentityEvent = Callable[[Session, str, dict[str, object]], None]


def publish(session: Session, kind: str, data: dict[str, object]) -> None:
    session.execute(
        outbox.insert().values(
            id=uuid4(),
            type=kind,
            version=1,
            occurred_at=datetime.now(UTC),
            producer="identity",
            data=data,
        )
    )
