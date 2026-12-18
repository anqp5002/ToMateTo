"""Migrate ToMateTo data from `public` into the 5 isolated service schemas (B-Duc2)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import Final

from psycopg import sql
from sqlalchemy import Connection, Engine, text

from db.connection import database_url, make_engine

SERVICE_SCHEMAS: Final[tuple[str, ...]] = (
    "identity",
    "content",
    "social",
    "notification",
    "discovery",
)


def _table_exists_in_public(connection: Connection, table_name: str) -> bool:
    regclass = connection.execute(
        text("SELECT to_regclass(:qualified)"),
        {"qualified": f"public.{table_name}"},
    ).scalar_one()
    return regclass is not None


def _copy_table(
    connection: Connection,
    *,
    target_schema: str,
    table_name: str,
    columns: tuple[str, ...],
    where_sql: str | None = None,
    conflict_target: str | None = None,
) -> int:
    if target_schema not in SERVICE_SCHEMAS:
        raise ValueError(f"Unsupported target schema: {target_schema!r}")
    if not _table_exists_in_public(connection, table_name):
        return 0

    col_identifiers = sql.SQL(", ").join(sql.Identifier(col) for col in columns)
    target_ident = sql.Identifier(target_schema, table_name)
    source_ident = sql.Identifier("public", table_name)
    on_conflict = (
        sql.SQL("ON CONFLICT ({col}) DO NOTHING").format(col=sql.Identifier(conflict_target))
        if conflict_target is not None
        else sql.SQL("ON CONFLICT DO NOTHING")
    )

    if where_sql is None:
        stmt = sql.SQL(
            "INSERT INTO {target} ({cols}) SELECT {cols} FROM {source} {on_conflict}"
        ).format(
            target=target_ident,
            cols=col_identifiers,
            source=source_ident,
            on_conflict=on_conflict,
        )
    else:
        stmt = sql.SQL(
            "INSERT INTO {target} ({cols}) SELECT {cols} FROM {source} WHERE {cond} {on_conflict}"
        ).format(
            target=target_ident,
            cols=col_identifiers,
            source=source_ident,
            cond=sql.SQL(where_sql),
            on_conflict=on_conflict,
        )

    raw_conn = connection.connection.driver_connection
    sql_text = stmt.as_string(raw_conn)
    connection.execute(text(sql_text))
    count = connection.execute(
        text(
            sql.SQL("SELECT count(*) FROM {target}").format(target=target_ident).as_string(raw_conn)
        )
    ).scalar_one()
    return int(count)


def _sync_identity_sequence(connection: Connection, schema: str, table_name: str) -> None:
    if schema not in SERVICE_SCHEMAS:
        raise ValueError(f"Unsupported schema: {schema!r}")
    qualified = f"{schema}.{table_name}"
    raw_conn = connection.connection.driver_connection
    stmt = sql.SQL(
        "SELECT setval(pg_get_serial_sequence({qualified}, 'id'), COALESCE(MAX(id), 1)) "
        "FROM {target}"
    ).format(
        qualified=sql.Literal(qualified),
        target=sql.Identifier(schema, table_name),
    )
    connection.exec_driver_sql(stmt.as_string(raw_conn))


def migrate_identity(connection: Connection) -> dict[str, int]:
    """Copy `identity` tables from `public` and synchronize BIGINT IDENTITY sequences."""
    counts: dict[str, int] = {}
    counts["users"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="users",
        columns=(
            "id",
            "email",
            "email_normalized",
            "username",
            "username_normalized",
            "password_hash",
            "display_name",
            "bio",
            "city",
            "social_links",
            "public_profile_fields",
            "avatar_media_id",
            "cover_media_id",
            "token_version",
            "is_active",
            "created_at",
            "updated_at",
        ),
    )
    counts["pending_registrations"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="pending_registrations",
        columns=(
            "email_normalized",
            "email",
            "display_name",
            "username",
            "password_hash",
            "otp_hash",
            "request_hash",
            "expires_at",
            "failed_attempts",
        ),
    )
    # Copy the entire rotation history after users, including revoked tokens.
    counts["refresh_sessions"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="refresh_sessions",
        columns=(
            "token_hash",
            "session_id",
            "user_id",
            "token_version",
            "expires_at",
            "access_expires_at",
            "rotated_at",
            "revoked_at",
        ),
    )
    counts["password_resets"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="password_resets",
        columns=(
            "id",
            "user_id",
            "otp_hash",
            "failed_attempts",
            "created_at",
            "otp_expires_at",
            "verified_at",
            "invalidated_at",
            "reset_token_hash",
            "reset_expires_at",
            "consumed_at",
        ),
    )
    counts["revoked_tokens"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="revoked_tokens",
        columns=("jti", "user_id", "expires_at", "revoked_at"),
    )
    counts["outbox"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="outbox",
        columns=("id", "type", "version", "producer", "occurred_at", "data", "published_at"),
        where_sql="producer = 'identity'",
    )
    counts["processed_events"] = _copy_table(
        connection,
        target_schema="identity",
        table_name="processed_events",
        columns=("consumer", "event_id", "processed_at"),
        where_sql="consumer = 'identity' OR consumer LIKE 'identity.%'",
    )
    for table_name in ("users", "password_resets"):
        _sync_identity_sequence(connection, "identity", table_name)
    return counts


def migrate_content(connection: Connection) -> dict[str, int]:
    """Copy `content` tables from `public` and synchronize BIGINT IDENTITY sequences."""
    counts: dict[str, int] = {}
    counts["media_assets"] = _copy_table(
        connection,
        target_schema="content",
        table_name="media_assets",
        columns=(
            "id",
            "owner_id",
            "purpose",
            "state",
            "provider",
            "storage_key",
            "url",
            "input_size_bytes",
            "stored_size_bytes",
            "mime_type",
            "width",
            "height",
            "created_at",
            "expires_at",
            "consumed_at",
            "deleted_at",
        ),
    )
    counts["dishes"] = _copy_table(
        connection,
        target_schema="content",
        table_name="dishes",
        columns=("id", "name", "name_normalized", "is_seed", "created_at"),
    )
    counts["restaurants"] = _copy_table(
        connection,
        target_schema="content",
        table_name="restaurants",
        columns=("id", "name", "name_normalized", "address", "latitude", "longitude", "created_at"),
    )
    counts["tags"] = _copy_table(
        connection,
        target_schema="content",
        table_name="tags",
        columns=("id", "name", "name_normalized", "created_at"),
    )
    counts["posts"] = _copy_table(
        connection,
        target_schema="content",
        table_name="posts",
        columns=(
            "id",
            "user_id",
            "dish_id",
            "restaurant_id",
            "caption",
            "feeling",
            "location_name",
            "location_address",
            "latitude",
            "longitude",
            "price_range",
            "recipe_ingredients",
            "recipe_steps",
            "is_hidden",
            "created_at",
            "updated_at",
        ),
    )
    counts["post_images"] = _copy_table(
        connection,
        target_schema="content",
        table_name="post_images",
        columns=("id", "post_id", "media_id", "position"),
        conflict_target="id",
    )
    counts["post_tags"] = _copy_table(
        connection,
        target_schema="content",
        table_name="post_tags",
        columns=("post_id", "tag_id"),
    )
    counts["media_cleanup_jobs"] = _copy_table(
        connection,
        target_schema="content",
        table_name="media_cleanup_jobs",
        columns=(
            "id",
            "media_id",
            "created_at",
            "next_attempt_at",
            "attempts",
            "completed_at",
            "last_error_code",
        ),
    )
    counts["profile_media_grants"] = _copy_table(
        connection,
        target_schema="content",
        table_name="profile_media_grants",
        columns=("media_id", "user_id", "purpose", "is_public", "updated_at"),
    )
    counts["outbox"] = _copy_table(
        connection,
        target_schema="content",
        table_name="outbox",
        columns=("id", "type", "version", "producer", "occurred_at", "data", "published_at"),
        where_sql="producer = 'content'",
    )
    counts["processed_events"] = _copy_table(
        connection,
        target_schema="content",
        table_name="processed_events",
        columns=("consumer", "event_id", "processed_at"),
        where_sql="consumer = 'content' OR consumer LIKE 'content.%'",
    )
    for table_name in (
        "dishes",
        "restaurants",
        "tags",
        "posts",
        "post_images",
        "media_cleanup_jobs",
    ):
        _sync_identity_sequence(connection, "content", table_name)
    return counts


def migrate_social(connection: Connection) -> dict[str, int]:
    """Copy `social` tables from `public` and synchronize BIGINT IDENTITY sequences."""
    counts: dict[str, int] = {}
    counts["likes"] = _copy_table(
        connection,
        target_schema="social",
        table_name="likes",
        columns=("user_id", "post_id", "created_at"),
    )
    counts["follows"] = _copy_table(
        connection,
        target_schema="social",
        table_name="follows",
        columns=("follower_id", "followee_id", "created_at"),
    )
    counts["collections"] = _copy_table(
        connection,
        target_schema="social",
        table_name="collections",
        columns=("id", "user_id", "name", "name_normalized", "is_default", "created_at"),
    )
    counts["collection_items"] = _copy_table(
        connection,
        target_schema="social",
        table_name="collection_items",
        columns=("collection_id", "post_id", "added_at"),
    )
    counts["reports"] = _copy_table(
        connection,
        target_schema="social",
        table_name="reports",
        columns=(
            "id",
            "reporter_id",
            "post_id",
            "original_post_id",
            "reason",
            "evidence_snapshot",
            "created_at",
        ),
    )
    counts["user_blocks"] = _copy_table(
        connection,
        target_schema="social",
        table_name="user_blocks",
        columns=("blocker_id", "blocked_id", "created_at"),
    )
    counts["author_posts"] = _copy_table(
        connection,
        target_schema="social",
        table_name="author_posts",
        columns=(
            "post_id",
            "author_id",
            "dish_id",
            "dish_name",
            "caption",
            "first_image_url",
            "is_hidden",
            "created_at",
            "updated_at",
        ),
    )
    counts["outbox"] = _copy_table(
        connection,
        target_schema="social",
        table_name="outbox",
        columns=("id", "type", "version", "producer", "occurred_at", "data", "published_at"),
        where_sql="producer = 'social'",
    )
    counts["processed_events"] = _copy_table(
        connection,
        target_schema="social",
        table_name="processed_events",
        columns=("consumer", "event_id", "processed_at"),
        where_sql="consumer = 'social' OR consumer LIKE 'social.%'",
    )
    for table_name in ("collections", "reports"):
        _sync_identity_sequence(connection, "social", table_name)
    return counts


def migrate_notification(connection: Connection) -> dict[str, int]:
    """Copy `notification` tables from `public` and synchronize BIGINT IDENTITY sequences."""
    counts: dict[str, int] = {}
    counts["user_devices"] = _copy_table(
        connection,
        target_schema="notification",
        table_name="user_devices",
        columns=("id", "user_id", "push_token", "platform", "created_at", "last_active_at"),
    )
    counts["notifications"] = _copy_table(
        connection,
        target_schema="notification",
        table_name="notifications",
        columns=("id", "user_id", "actor_id", "post_id", "type", "read_at", "created_at"),
    )
    counts["outbox"] = _copy_table(
        connection,
        target_schema="notification",
        table_name="outbox",
        columns=("id", "type", "version", "producer", "occurred_at", "data", "published_at"),
        where_sql="producer = 'notification'",
    )
    counts["processed_events"] = _copy_table(
        connection,
        target_schema="notification",
        table_name="processed_events",
        columns=("consumer", "event_id", "processed_at"),
        where_sql="consumer = 'notification' OR consumer LIKE 'notification.%'",
    )
    for table_name in ("user_devices", "notifications"):
        _sync_identity_sequence(connection, "notification", table_name)
    return counts


def migrate_discovery(connection: Connection) -> dict[str, int]:
    """Copy `discovery` tables from `public` and synchronize BIGINT IDENTITY sequences."""
    counts: dict[str, int] = {}
    counts["chat_sessions"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="chat_sessions",
        columns=("id", "user_id", "context_json", "created_at", "ended_at"),
    )
    chat_message_cols = (
        "id",
        "session_id",
        "reply_to_id",
        "role",
        "content",
        "status",
        "post_draft",
        "processing_version",
        "processing_expires_at",
        "created_at",
        "updated_at",
    )
    _copy_table(
        connection,
        target_schema="discovery",
        table_name="chat_messages",
        columns=chat_message_cols,
        where_sql="reply_to_id IS NULL",
    )
    counts["chat_messages"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="chat_messages",
        columns=chat_message_cols,
        where_sql="reply_to_id IS NOT NULL",
    )
    counts["trending_runs"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="trending_runs",
        columns=("id", "window_start", "window_end", "formula_version", "published_at"),
    )
    counts["trending_post_snapshots"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="trending_post_snapshots",
        columns=("run_id", "post_id", "score"),
    )
    counts["trending_dish_snapshots"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="trending_dish_snapshots",
        columns=("run_id", "dish_id", "score"),
    )
    counts["trending_tag_snapshots"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="trending_tag_snapshots",
        columns=("run_id", "tag_id", "score"),
    )
    counts["rm_dishes"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="rm_dishes",
        columns=("id", "name", "name_normalized", "updated_at"),
    )
    # Only the one-off importer reads public.dishes. Include seed dishes that
    # have no posts and therefore never produced a PostCreated event.
    if _table_exists_in_public(connection, "dishes"):
        connection.execute(text("""
            INSERT INTO discovery.rm_dishes (id, name, name_normalized, is_seed, updated_at)
            SELECT id, name, name_normalized, true, created_at
            FROM public.dishes WHERE is_seed
            ON CONFLICT (id) DO UPDATE SET is_seed = true
        """))
        counts["rm_dishes"] = connection.execute(
            text("SELECT count(*) FROM discovery.rm_dishes")
        ).scalar_one()
    counts["rm_restaurants"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="rm_restaurants",
        columns=("id", "name", "name_normalized", "address", "latitude", "longitude", "updated_at"),
    )
    counts["search_documents"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="search_documents",
        columns=(
            "post_id",
            "author_id",
            "dish_id",
            "dish_name",
            "dish_name_normalized",
            "caption",
            "caption_normalized",
            "tags",
            "restaurant_id",
            "restaurant_name",
            "first_image_url",
            "is_hidden",
            "created_at",
            "updated_at",
        ),
    )
    counts["rm_engagement_events"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="rm_engagement_events",
        columns=("post_id", "actor_id", "event_type", "occurred_at"),
    )
    counts["outbox"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="outbox",
        columns=("id", "type", "version", "producer", "occurred_at", "data", "published_at"),
        where_sql="producer = 'discovery'",
    )
    counts["processed_events"] = _copy_table(
        connection,
        target_schema="discovery",
        table_name="processed_events",
        columns=("consumer", "event_id", "processed_at"),
        where_sql="consumer = 'discovery' OR consumer LIKE 'discovery.%'",
    )
    for table_name in ("chat_sessions", "chat_messages", "trending_runs"):
        _sync_identity_sequence(connection, "discovery", table_name)
    return counts


SCHEMA_MIGRATORS: Final[dict[str, Callable[[Connection], dict[str, int]]]] = {
    "identity": migrate_identity,
    "content": migrate_content,
    "social": migrate_social,
    "notification": migrate_notification,
    "discovery": migrate_discovery,
}


def migrate_all(
    engine: Engine,
    *,
    schemas: tuple[str, ...] = SERVICE_SCHEMAS,
) -> dict[str, dict[str, int]]:
    """Run public-to-schema data migration inside one transaction across requested schemas."""
    for schema in schemas:
        if schema not in SCHEMA_MIGRATORS:
            raise ValueError(f"Unknown service schema: {schema!r}")

    summary: dict[str, dict[str, int]] = {}
    with engine.begin() as connection:
        for schema in schemas:
            summary[schema] = SCHEMA_MIGRATORS[schema](connection)
    return summary


def main() -> None:
    """CLI entrypoint for `migrate_public_to_schemas.py`."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="Target PostgreSQL URL (postgresql+psycopg://...). Defaults to DATABASE_URL.",
    )
    parser.add_argument(
        "--schema",
        action="append",
        choices=SERVICE_SCHEMAS,
        dest="schemas",
        help="Optional specific schema(s) to migrate; defaults to all 5 schemas.",
    )
    args = parser.parse_args()
    url = args.database_url or database_url()
    selected = tuple(args.schemas) if args.schemas else SERVICE_SCHEMAS
    engine = make_engine(url)
    try:
        summary = migrate_all(engine, schemas=selected)
        print(json.dumps(summary, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
