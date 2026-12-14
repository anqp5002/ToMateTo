"""Discovery's local projections of events produced by the other services."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Column, DateTime, MetaData, Table, Text, tuple_
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import Uuid

from tomateto.service_kit.events import Event

metadata = MetaData(schema="public")

search_documents = Table(
    "search_documents",
    metadata,
    Column("post_id", BigInteger, primary_key=True),
    Column("author_id", BigInteger, index=True),
    Column("dish_name", Text),
    Column("caption", Text),
    Column("restaurant_id", BigInteger),
    Column("first_image_url", Text),
    Column("tags", JSONB),
    Column("created_at", DateTime(timezone=True)),
    Column("is_hidden", Boolean, nullable=False),
    Column("is_deleted", Boolean, nullable=False),
    Column("event_at", DateTime(timezone=True), nullable=False),
    Column("event_id", Uuid, nullable=False),
)

profiles = Table(
    "search_profiles",
    metadata,
    Column("user_id", BigInteger, primary_key=True),
    Column("display_name", Text),
    Column("avatar_url", Text),
    Column("public_fields", JSONB),
    Column("is_deactivated", Boolean, nullable=False),
    Column("event_at", DateTime(timezone=True), nullable=False),
    Column("event_id", Uuid, nullable=False),
)

blocks = Table(
    "search_blocks",
    metadata,
    Column("blocker_id", BigInteger, primary_key=True),
    Column("blocked_id", BigInteger, primary_key=True),
    Column("active", Boolean, nullable=False),
    Column("event_at", DateTime(timezone=True), nullable=False),
    Column("event_id", Uuid, nullable=False),
)

likes = Table(
    "search_post_likes",
    metadata,
    Column("post_id", BigInteger, primary_key=True),
    Column("liker_id", BigInteger, primary_key=True),
    Column("author_id", BigInteger, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("event_at", DateTime(timezone=True), nullable=False),
    Column("event_id", Uuid, nullable=False),
)


def _upsert(
    session: Session,
    table: Table,
    event: Event,
    values: dict[str, Any],
    *,
    final: ColumnElement[bool] | None = None,
    terminal: bool = False,
) -> None:
    statement = insert(table).values(**values, event_at=event.occurred_at, event_id=event.id)
    applied = tuple_(table.c.event_at, table.c.event_id)
    incoming = tuple_(statement.excluded.event_at, statement.excluded.event_id)
    condition = applied < incoming
    if final is not None:
        condition = ~final if terminal else ~final & condition
    primary = list(table.primary_key.columns)
    keys = {column.name for column in primary}
    updates = {
        name: statement.excluded[name]
        for name in values.keys() | {"event_at", "event_id"}
        if name not in keys
    }
    if event.type == "UserRegistered":
        session.execute(statement.on_conflict_do_nothing(index_elements=primary))
        return
    session.execute(
        statement.on_conflict_do_update(
            index_elements=primary,
            set_=updates,
            where=condition,
        )
    )


def _post(session: Session, event: Event) -> None:
    payload = event.data
    values: dict[str, Any] = {
        "post_id": int(payload["postId"]),
        "is_hidden": True,
        "is_deleted": event.type == "PostDeleted",
    }
    if event.type != "PostDeleted":
        values.update(
            author_id=int(payload["authorId"]),
            dish_name=payload["dishName"],
            caption=payload["caption"],
            tags=payload["tags"],
            restaurant_id=int(payload["restaurantId"]) if payload["restaurantId"] else None,
            first_image_url=payload["firstImageUrl"],
            is_hidden=payload["isHidden"],
            created_at=datetime.fromisoformat(payload["createdAt"]),
        )
    _upsert(
        session,
        search_documents,
        event,
        values,
        final=search_documents.c.is_deleted,
        terminal=event.type == "PostDeleted",
    )


def _profile(session: Session, event: Event) -> None:
    payload = event.data
    inactive = event.type == "UserDeactivated"
    # A visibility change must also remove previously public profile data.
    public = payload.get("publicProfileFields", [])
    show_name = event.type == "UserRegistered" or "displayName" in public
    values = {
        "user_id": int(payload["userId"]),
        "display_name": payload.get("displayName") if show_name and not inactive else None,
        "avatar_url": payload.get("avatarUrl") if "avatarUrl" in public and not inactive else None,
        "public_fields": payload.get("publicProfileFields"),
        "is_deactivated": inactive,
    }
    _upsert(session, profiles, event, values, final=profiles.c.is_deactivated, terminal=inactive)


def project_event(session: Session, event: Event) -> None:
    if event.type in {"PostCreated", "PostUpdated", "PostDeleted"}:
        _post(session, event)
    elif event.type in {"UserRegistered", "UserProfileUpdated", "UserDeactivated"}:
        _profile(session, event)
    elif event.type == "UserBlocked":
        _upsert(
            session,
            blocks,
            event,
            {
                "blocker_id": int(event.data["blockerId"]),
                "blocked_id": int(event.data["blockedId"]),
                "active": event.data["blocked"],
            },
        )
    elif event.type == "PostLiked":
        _upsert(
            session,
            likes,
            event,
            {
                "post_id": int(event.data["postId"]),
                "liker_id": int(event.data["likerId"]),
                "author_id": int(event.data["authorId"]),
                "active": event.data["liked"],
            },
        )
