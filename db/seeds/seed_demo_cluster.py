"""Deterministic, idempotent demo data seeder across the 5 isolated schemas (C-Duc1)."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from uuid import UUID

import bcrypt
from psycopg import sql
from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import make_url

from db.connection import database_url, make_engine
from db.seeds.image_fixtures import png
from tomateto.services.content.domain.normalization import normalize_name

SERVICE_SCHEMAS: Final[tuple[str, ...]] = (
    "identity",
    "content",
    "social",
    "notification",
    "discovery",
)

DEMO_NOW: Final[datetime] = datetime(2026, 12, 18, 8, 0, 0, tzinfo=UTC)
DEMO_PNG_BYTES: Final[bytes] = png(16, 16)
DEMO_PASSWORD_HASH: Final[str] = bcrypt.hashpw(
    b"tomateto-demo-only", bcrypt.gensalt(rounds=4)
).decode("utf-8")

IDENTITY_TABLES: Final[dict[str, tuple[str, ...]]] = {
    "identity": ("users", "password_resets"),
    "content": (
        "dishes",
        "restaurants",
        "tags",
        "posts",
        "post_images",
        "media_cleanup_jobs",
    ),
    "social": ("collections", "reports"),
    "notification": ("user_devices", "notifications"),
    "discovery": ("chat_sessions", "chat_messages", "trending_runs"),
}

ALL_SCHEMA_TABLES: Final[dict[str, tuple[str, ...]]] = {
    "identity": (
        "users",
        "pending_registrations",
        "refresh_sessions",
        "password_resets",
        "revoked_tokens",
        "outbox",
        "processed_events",
    ),
    "content": (
        "media_assets",
        "dishes",
        "restaurants",
        "tags",
        "posts",
        "post_images",
        "post_tags",
        "media_cleanup_jobs",
        "profile_media_grants",
        "outbox",
        "processed_events",
    ),
    "social": (
        "likes",
        "follows",
        "collections",
        "collection_items",
        "reports",
        "user_blocks",
        "author_posts",
        "outbox",
        "processed_events",
    ),
    "notification": (
        "user_devices",
        "notifications",
        "outbox",
        "processed_events",
    ),
    "discovery": (
        "chat_sessions",
        "chat_messages",
        "trending_runs",
        "trending_post_snapshots",
        "trending_dish_snapshots",
        "trending_tag_snapshots",
        "rm_dishes",
        "rm_restaurants",
        "search_documents",
        "rm_engagement_events",
        "outbox",
        "processed_events",
    ),
}

_DEMO_USERS: Final[tuple[dict[str, Any], ...]] = (
    {
        "id": 1,
        "email": "linh.nguyen@tomateto.demo",
        "email_normalized": "linh.nguyen@tomateto.demo",
        "username": "linhnguyen",
        "username_normalized": "linhnguyen",
        "password_hash": DEMO_PASSWORD_HASH,
        "display_name": "Linh Nguyễn",
        "bio": "Mê phở Hà Nội và các quán ăn gia truyền.",
        "city": "Hà Nội",
        "social_links": {"instagram": "https://instagram.com/linh.food"},
        "public_profile_fields": ["displayName", "bio", "avatarUrl", "city", "socialLinks"],
        "avatar_media_id": UUID(int=101),
        "cover_media_id": UUID(int=201),
        "token_version": 0,
        "is_active": True,
        "created_at": DEMO_NOW - timedelta(days=30),
        "updated_at": DEMO_NOW - timedelta(days=1),
    },
    {
        "id": 2,
        "email": "minh.tran@tomateto.demo",
        "email_normalized": "minh.tran@tomateto.demo",
        "username": "minhtran",
        "username_normalized": "minhtran",
        "password_hash": DEMO_PASSWORD_HASH,
        "display_name": "Minh Trần",
        "bio": "Săn quán ngon quanh quận 1 và quận 3.",
        "city": "TP. Hồ Chí Minh",
        "social_links": {"threads": "https://threads.net/@minhtran.eats"},
        "public_profile_fields": ["displayName", "bio", "avatarUrl", "city"],
        "avatar_media_id": UUID(int=102),
        "cover_media_id": UUID(int=202),
        "token_version": 0,
        "is_active": True,
        "created_at": DEMO_NOW - timedelta(days=25),
        "updated_at": DEMO_NOW - timedelta(days=1),
    },
    {
        "id": 3,
        "email": "an.le@tomateto.demo",
        "email_normalized": "an.le@tomateto.demo",
        "username": "anle",
        "username_normalized": "anle",
        "password_hash": DEMO_PASSWORD_HASH,
        "display_name": "An Lê",
        "bio": "Thích nấu ăn tại nhà và chia sẻ công thức.",
        "city": "Đà Nẵng",
        "social_links": {},
        "public_profile_fields": ["displayName", "bio", "city"],
        "avatar_media_id": UUID(int=103),
        "cover_media_id": None,
        "token_version": 0,
        "is_active": True,
        "created_at": DEMO_NOW - timedelta(days=20),
        "updated_at": DEMO_NOW - timedelta(days=2),
    },
    {
        "id": 4,
        "email": "hoa.pham@tomateto.demo",
        "email_normalized": "hoa.pham@tomateto.demo",
        "username": "hoapham",
        "username_normalized": "hoapham",
        "password_hash": DEMO_PASSWORD_HASH,
        "display_name": "Hoa Phạm",
        "bio": "Review đồ ngọt và cà phê cuối tuần.",
        "city": "Hà Nội",
        "social_links": {},
        "public_profile_fields": ["displayName", "avatarUrl"],
        "avatar_media_id": UUID(int=104),
        "cover_media_id": None,
        "token_version": 0,
        "is_active": True,
        "created_at": DEMO_NOW - timedelta(days=15),
        "updated_at": DEMO_NOW - timedelta(days=2),
    },
)

_DEMO_DISHES: Final[tuple[tuple[int, str], ...]] = (
    (1, "Phở bò tái chín"),
    (2, "Bún chả Hà Nội"),
    (3, "Cơm tấm sườn bì chả"),
    (4, "Bánh mì thịt nướng"),
    (5, "Bún bò Huế"),
    (6, "Gỏi cuốn tôm thịt"),
    (7, "Cao lầu Hội An"),
    (8, "Chè khúc bạch"),
)

_DEMO_RESTAURANTS: Final[tuple[tuple[int, str, str, float, float], ...]] = (
    (1, "Phở Gia Truyền Bát Đàn", "49 Bát Đàn, Hoàn Kiếm, Hà Nội", 21.0338, 105.8466),
    (2, "Bún Chả Hàng Quạt", "74 Hàng Quạt, Hoàn Kiếm, Hà Nội", 21.0321, 105.8482),
    (3, "Cơm Tấm Ba Ghiền", "84 Đặng Văn Ngữ, Phú Nhuận, TP. HCM", 10.7931, 106.6708),
    (4, "Bánh Mì Huỳnh Hoa", "26 Lê Thị Riêng, Quận 1, TP. HCM", 10.7716, 106.6924),
    (5, "Bếp Mì Quảng Đà Thành", "12 Trần Phú, Hải Châu, Đà Nẵng", 16.0678, 108.2244),
)

_DEMO_TAGS: Final[tuple[tuple[int, str], ...]] = (
    (1, "an-sang"),
    (2, "ha-noi"),
    (3, "sai-gon"),
    (4, "mon-nuoc"),
    (5, "via-he"),
    (6, "gia-binh-dan"),
)

_PRICE_RANGES: Final[tuple[str, ...]] = (
    "UNDER_50K",
    "FROM_50K_TO_100K",
    "FROM_100K_TO_200K",
    "ABOVE_200K",
)


def _require_safe_reset(engine: Engine) -> None:
    db_name = engine.url.database or ""
    if not db_name.endswith("_test") or os.environ.get("ALLOW_TEST_DATABASE_RESET") != "1":
        raise RuntimeError(
            f"Reset requires a *_test database (got {db_name!r}) " "and ALLOW_TEST_DATABASE_RESET=1"
        )


def _demo_uuid(index: int) -> UUID:
    return UUID(int=index)


def _insert_rows(
    connection: Connection,
    *,
    schema: str,
    table: str,
    rows: list[dict[str, Any]],
    conflict_cols: tuple[str, ...] | None = None,
) -> None:
    if not rows:
        return
    columns = tuple(rows[0].keys())
    raw_conn = connection.connection.driver_connection
    col_idents = sql.SQL(", ").join(sql.Identifier(col) for col in columns)
    placeholders = sql.SQL(", ").join(sql.Placeholder(col) for col in columns)
    conflict_clause: sql.Composable
    if conflict_cols:
        conflict_idents = sql.SQL(", ").join(sql.Identifier(col) for col in conflict_cols)
        conflict_clause = sql.SQL("ON CONFLICT ({cols}) DO NOTHING").format(cols=conflict_idents)
    else:
        conflict_clause = sql.SQL("ON CONFLICT DO NOTHING")
    stmt = sql.SQL("INSERT INTO {tbl} ({cols}) VALUES ({vals}) {conflict}").format(
        tbl=sql.Identifier(schema, table),
        cols=col_idents,
        vals=placeholders,
        conflict=conflict_clause,
    )
    sql_text = stmt.as_string(raw_conn)
    for row in rows:
        connection.exec_driver_sql(sql_text, row)


def _truncate_all_schemas(connection: Connection) -> None:
    raw_conn = connection.connection.driver_connection
    for schema in SERVICE_SCHEMAS:
        targets = sql.SQL(", ").join(
            sql.Identifier(schema, tbl) for tbl in ALL_SCHEMA_TABLES[schema]
        )
        stmt = sql.SQL("TRUNCATE TABLE {targets} RESTART IDENTITY CASCADE").format(targets=targets)
        connection.exec_driver_sql(stmt.as_string(raw_conn))


def _sync_sequences(connection: Connection) -> None:
    raw_conn = connection.connection.driver_connection
    for schema, tables in IDENTITY_TABLES.items():
        for table in tables:
            qualified = f"{schema}.{table}"
            stmt = sql.SQL(
                "SELECT setval("
                "pg_get_serial_sequence({qualified}, 'id'), "
                "COALESCE((SELECT MAX(id) FROM {tbl}), 1), "
                "EXISTS (SELECT 1 FROM {tbl})"
                ")"
            ).format(
                qualified=sql.Literal(qualified),
                tbl=sql.Identifier(schema, table),
            )
            connection.exec_driver_sql(stmt.as_string(raw_conn))


def _collect_counts(connection: Connection) -> dict[str, dict[str, int]]:
    raw_conn = connection.connection.driver_connection
    summary: dict[str, dict[str, int]] = {}
    for schema in SERVICE_SCHEMAS:
        schema_counts: dict[str, int] = {}
        for table in ALL_SCHEMA_TABLES[schema]:
            stmt = sql.SQL("SELECT count(*) FROM {tbl}").format(tbl=sql.Identifier(schema, table))
            count = connection.execute(text(stmt.as_string(raw_conn))).scalar_one()
            schema_counts[table] = int(count)
        summary[schema] = schema_counts
    return summary


def _write_media_fixtures(media_root: Path) -> None:
    for i in range(1, 11):
        target = media_root / "demo" / f"post_{i:03}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(DEMO_PNG_BYTES)
    for i in range(101, 105):
        target = media_root / "demo" / f"avatar_{i}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(DEMO_PNG_BYTES)
    for i in range(201, 203):
        target = media_root / "demo" / f"cover_{i}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(DEMO_PNG_BYTES)


def _seed_identity(connection: Connection) -> None:
    _insert_rows(
        connection,
        schema="identity",
        table="users",
        rows=[
            {
                **user,
                "social_links": json.dumps(user["social_links"]),
            }
            for user in _DEMO_USERS
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="pending_registrations",
        rows=[
            {
                "email_normalized": "pending.guest@tomateto.demo",
                "email": "pending.guest@tomateto.demo",
                "display_name": "Khách Chờ Xác Thực",
                "username": "pendingguest",
                "password_hash": DEMO_PASSWORD_HASH,
                "otp_hash": "demo-otp-hash-001",
                "request_hash": "demo-req-hash-001",
                "expires_at": DEMO_NOW + timedelta(minutes=15),
                "failed_attempts": 0,
            }
        ],
        conflict_cols=("email_normalized",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="refresh_sessions",
        rows=[
            {
                "token_hash": f"demo-refresh-token-hash-{i:03}",
                "session_id": _demo_uuid(1000 + i),
                "user_id": i,
                "token_version": 0,
                "expires_at": DEMO_NOW + timedelta(days=14),
                "access_expires_at": DEMO_NOW + timedelta(hours=1),
                "rotated_at": None,
                "revoked_at": None,
            }
            for i in range(1, 3)
        ],
        conflict_cols=("token_hash",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="password_resets",
        rows=[
            {
                "id": 1,
                "user_id": 1,
                "otp_hash": "demo-reset-otp-hash-001",
                "failed_attempts": 0,
                "created_at": DEMO_NOW - timedelta(days=5),
                "otp_expires_at": DEMO_NOW - timedelta(days=5) + timedelta(minutes=10),
                "verified_at": DEMO_NOW - timedelta(days=5) + timedelta(minutes=2),
                "invalidated_at": None,
                "reset_token_hash": "demo-reset-token-hash-001",
                "reset_expires_at": DEMO_NOW - timedelta(days=5) + timedelta(minutes=20),
                "consumed_at": DEMO_NOW - timedelta(days=5) + timedelta(minutes=3),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="revoked_tokens",
        rows=[
            {
                "jti": _demo_uuid(1101),
                "user_id": 2,
                "expires_at": DEMO_NOW + timedelta(hours=1),
                "revoked_at": DEMO_NOW - timedelta(minutes=30),
            }
        ],
        conflict_cols=("jti",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="outbox",
        rows=[
            {
                "id": _demo_uuid(1201),
                "type": "UserRegistered",
                "version": 1,
                "producer": "identity",
                "occurred_at": DEMO_NOW - timedelta(days=30),
                "data": json.dumps({"userId": 1, "displayName": "Linh Nguyễn"}),
                "published_at": DEMO_NOW - timedelta(days=30),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="identity",
        table="processed_events",
        rows=[
            {
                "consumer": "identity",
                "event_id": _demo_uuid(1301),
                "processed_at": DEMO_NOW - timedelta(days=1),
            }
        ],
        conflict_cols=("consumer", "event_id"),
    )


def _seed_content(connection: Connection) -> list[dict[str, Any]]:
    media_rows: list[dict[str, Any]] = []
    for i in range(1, 11):
        media_id = _demo_uuid(i)
        media_rows.append(
            {
                "id": media_id,
                "owner_id": 1 + ((i - 1) % 4),
                "purpose": "POST",
                "state": "ATTACHED",
                "provider": "local-demo",
                "storage_key": f"demo/post_{i:03}.png",
                "url": f"/media/{media_id}",
                "input_size_bytes": len(DEMO_PNG_BYTES),
                "stored_size_bytes": len(DEMO_PNG_BYTES),
                "mime_type": "image/png",
                "width": 16,
                "height": 16,
                "created_at": DEMO_NOW - timedelta(hours=4),
                "expires_at": DEMO_NOW + timedelta(days=7),
                "consumed_at": DEMO_NOW - timedelta(hours=3),
                "deleted_at": None,
            }
        )
    for idx, user in enumerate(_DEMO_USERS, 1):
        avatar_id = user["avatar_media_id"]
        media_rows.append(
            {
                "id": avatar_id,
                "owner_id": user["id"],
                "purpose": "AVATAR",
                "state": "ATTACHED",
                "provider": "local-demo",
                "storage_key": f"demo/avatar_{100 + idx}.png",
                "url": f"/media/{avatar_id}",
                "input_size_bytes": len(DEMO_PNG_BYTES),
                "stored_size_bytes": len(DEMO_PNG_BYTES),
                "mime_type": "image/png",
                "width": 16,
                "height": 16,
                "created_at": DEMO_NOW - timedelta(days=10),
                "expires_at": DEMO_NOW + timedelta(days=30),
                "consumed_at": DEMO_NOW - timedelta(days=10),
                "deleted_at": None,
            }
        )
        cover_id = user["cover_media_id"]
        if cover_id is not None:
            media_rows.append(
                {
                    "id": cover_id,
                    "owner_id": user["id"],
                    "purpose": "COVER",
                    "state": "ATTACHED",
                    "provider": "local-demo",
                    "storage_key": f"demo/cover_{200 + idx}.png",
                    "url": f"/media/{cover_id}",
                    "input_size_bytes": len(DEMO_PNG_BYTES),
                    "stored_size_bytes": len(DEMO_PNG_BYTES),
                    "mime_type": "image/png",
                    "width": 16,
                    "height": 16,
                    "created_at": DEMO_NOW - timedelta(days=10),
                    "expires_at": DEMO_NOW + timedelta(days=30),
                    "consumed_at": DEMO_NOW - timedelta(days=10),
                    "deleted_at": None,
                }
            )
    _insert_rows(
        connection, schema="content", table="media_assets", rows=media_rows, conflict_cols=("id",)
    )

    dish_rows = [
        {
            "id": dish_id,
            "name": name,
            "name_normalized": normalize_name(name),
            "is_seed": True,
            "created_at": DEMO_NOW - timedelta(days=20),
        }
        for dish_id, name in _DEMO_DISHES
    ]
    _insert_rows(
        connection, schema="content", table="dishes", rows=dish_rows, conflict_cols=("id",)
    )

    restaurant_rows = [
        {
            "id": rest_id,
            "name": name,
            "name_normalized": normalize_name(name),
            "address": address,
            "latitude": lat,
            "longitude": lon,
            "created_at": DEMO_NOW - timedelta(days=20),
        }
        for rest_id, name, address, lat, lon in _DEMO_RESTAURANTS
    ]
    _insert_rows(
        connection,
        schema="content",
        table="restaurants",
        rows=restaurant_rows,
        conflict_cols=("id",),
    )

    tag_rows = [
        {
            "id": tag_id,
            "name": name,
            "name_normalized": normalize_name(name),
            "created_at": DEMO_NOW - timedelta(days=20),
        }
        for tag_id, name in _DEMO_TAGS
    ]
    _insert_rows(connection, schema="content", table="tags", rows=tag_rows, conflict_cols=("id",))

    post_rows: list[dict[str, Any]] = []
    for i in range(1, 11):
        dish_id, dish_name = _DEMO_DISHES[(i - 1) % len(_DEMO_DISHES)]
        rest_id, rest_name, rest_addr, lat, lon = _DEMO_RESTAURANTS[
            (i - 1) % len(_DEMO_RESTAURANTS)
        ]
        user_id = 1 + ((i - 1) % len(_DEMO_USERS))
        created_at = DEMO_NOW - timedelta(hours=24 - i)
        post_rows.append(
            {
                "id": i,
                "user_id": user_id,
                "dish_id": dish_id,
                "restaurant_id": rest_id,
                "caption": f"Trải nghiệm {dish_name} tại {rest_name} #{i:02d}",
                "feeling": "Rất vừa miệng",
                "location_name": rest_name,
                "location_address": rest_addr,
                "latitude": lat,
                "longitude": lon,
                "price_range": _PRICE_RANGES[(i - 1) % len(_PRICE_RANGES)],
                "recipe_ingredients": ["Thịt bò", "Hành lá"] if i % 2 == 0 else [],
                "recipe_steps": ["Ninh xương 4 tiếng", "Trụng bánh phở"] if i % 2 == 0 else [],
                "is_hidden": False,
                "created_at": created_at,
                "updated_at": created_at,
            }
        )
    _insert_rows(connection, schema="content", table="posts", rows=post_rows, conflict_cols=("id",))

    post_image_rows = [
        {"id": i, "post_id": i, "media_id": _demo_uuid(i), "position": 0} for i in range(1, 11)
    ]
    _insert_rows(
        connection,
        schema="content",
        table="post_images",
        rows=post_image_rows,
        conflict_cols=("id",),
    )

    post_tag_rows = [
        {"post_id": i, "tag_id": 1 + ((i - 1) % len(_DEMO_TAGS))} for i in range(1, 11)
    ]
    _insert_rows(
        connection,
        schema="content",
        table="post_tags",
        rows=post_tag_rows,
        conflict_cols=("post_id", "tag_id"),
    )

    grant_rows: list[dict[str, Any]] = []
    for user in _DEMO_USERS:
        grant_rows.append(
            {
                "media_id": user["avatar_media_id"],
                "user_id": user["id"],
                "purpose": "AVATAR",
                "is_public": True,
                "updated_at": DEMO_NOW - timedelta(days=10),
            }
        )
        if user["cover_media_id"] is not None:
            grant_rows.append(
                {
                    "media_id": user["cover_media_id"],
                    "user_id": user["id"],
                    "purpose": "COVER",
                    "is_public": True,
                    "updated_at": DEMO_NOW - timedelta(days=10),
                }
            )
    _insert_rows(
        connection,
        schema="content",
        table="profile_media_grants",
        rows=grant_rows,
        conflict_cols=("media_id",),
    )

    _insert_rows(
        connection,
        schema="content",
        table="media_cleanup_jobs",
        rows=[
            {
                "id": 1,
                "media_id": _demo_uuid(1),
                "created_at": DEMO_NOW - timedelta(days=2),
                "next_attempt_at": DEMO_NOW - timedelta(days=2),
                "attempts": 1,
                "completed_at": DEMO_NOW - timedelta(days=2) + timedelta(minutes=1),
                "last_error_code": None,
            }
        ],
        conflict_cols=("id",),
    )

    _insert_rows(
        connection,
        schema="content",
        table="outbox",
        rows=[
            {
                "id": _demo_uuid(2201),
                "type": "PostCreated",
                "version": 1,
                "producer": "content",
                "occurred_at": DEMO_NOW - timedelta(hours=14),
                "data": json.dumps({"postId": 1, "authorId": 1, "dishId": 1}),
                "published_at": DEMO_NOW - timedelta(hours=14),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="content",
        table="processed_events",
        rows=[
            {
                "consumer": "content",
                "event_id": _demo_uuid(2301),
                "processed_at": DEMO_NOW - timedelta(hours=12),
            }
        ],
        conflict_cols=("consumer", "event_id"),
    )
    return post_rows


def _seed_social(connection: Connection, post_rows: list[dict[str, Any]]) -> None:
    like_rows = [
        {"user_id": 1, "post_id": 2, "created_at": DEMO_NOW - timedelta(hours=5)},
        {"user_id": 2, "post_id": 1, "created_at": DEMO_NOW - timedelta(hours=4)},
        {"user_id": 3, "post_id": 1, "created_at": DEMO_NOW - timedelta(hours=3)},
        {"user_id": 4, "post_id": 3, "created_at": DEMO_NOW - timedelta(hours=2)},
    ]
    _insert_rows(
        connection,
        schema="social",
        table="likes",
        rows=like_rows,
        conflict_cols=("user_id", "post_id"),
    )

    follow_rows = [
        {"follower_id": 1, "followee_id": 2, "created_at": DEMO_NOW - timedelta(days=10)},
        {"follower_id": 2, "followee_id": 1, "created_at": DEMO_NOW - timedelta(days=9)},
        {"follower_id": 3, "followee_id": 1, "created_at": DEMO_NOW - timedelta(days=8)},
    ]
    _insert_rows(
        connection,
        schema="social",
        table="follows",
        rows=follow_rows,
        conflict_cols=("follower_id", "followee_id"),
    )

    collection_rows = [
        {
            "id": user["id"],
            "user_id": user["id"],
            "name": "Đã lưu",
            "name_normalized": "da luu",
            "is_default": True,
            "created_at": DEMO_NOW - timedelta(days=15),
        }
        for user in _DEMO_USERS
    ]
    _insert_rows(
        connection,
        schema="social",
        table="collections",
        rows=collection_rows,
        conflict_cols=("id",),
    )

    collection_item_rows = [
        {"collection_id": 1, "post_id": 2, "added_at": DEMO_NOW - timedelta(hours=6)},
        {"collection_id": 2, "post_id": 1, "added_at": DEMO_NOW - timedelta(hours=5)},
    ]
    _insert_rows(
        connection,
        schema="social",
        table="collection_items",
        rows=collection_item_rows,
        conflict_cols=("collection_id", "post_id"),
    )

    _insert_rows(
        connection,
        schema="social",
        table="reports",
        rows=[
            {
                "id": 1,
                "reporter_id": 2,
                "post_id": 1,
                "original_post_id": 1,
                "reason": "Kiểm thử báo cáo nội dung demo",
                "evidence_snapshot": json.dumps(
                    {
                        "originalPostId": 1,
                        "authorId": 1,
                        "dishName": _DEMO_DISHES[0][1],
                        "capturedAt": DEMO_NOW.isoformat(),
                    }
                ),
                "created_at": DEMO_NOW - timedelta(hours=1),
            }
        ],
        conflict_cols=("id",),
    )

    _insert_rows(
        connection,
        schema="social",
        table="user_blocks",
        rows=[
            {
                "blocker_id": 4,
                "blocked_id": 3,
                "created_at": DEMO_NOW - timedelta(days=3),
            }
        ],
        conflict_cols=("blocker_id", "blocked_id"),
    )

    dish_by_id = dict(_DEMO_DISHES)
    author_post_rows = [
        {
            "post_id": post["id"],
            "author_id": post["user_id"],
            "dish_id": post["dish_id"],
            "dish_name": dish_by_id[post["dish_id"]],
            "caption": post["caption"],
            "first_image_url": f"/media/{_demo_uuid(int(post['id']))}",
            "is_hidden": post["is_hidden"],
            "created_at": post["created_at"],
            "updated_at": post["updated_at"],
        }
        for post in post_rows
    ]
    _insert_rows(
        connection,
        schema="social",
        table="author_posts",
        rows=author_post_rows,
        conflict_cols=("post_id",),
    )

    _insert_rows(
        connection,
        schema="social",
        table="outbox",
        rows=[
            {
                "id": _demo_uuid(3201),
                "type": "PostLiked",
                "version": 1,
                "producer": "social",
                "occurred_at": DEMO_NOW - timedelta(hours=4),
                "data": json.dumps({"postId": 1, "actorId": 2}),
                "published_at": DEMO_NOW - timedelta(hours=4),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="social",
        table="processed_events",
        rows=[
            {
                "consumer": "social.author_posts",
                "event_id": _demo_uuid(2201),
                "processed_at": DEMO_NOW - timedelta(hours=13),
            }
        ],
        conflict_cols=("consumer", "event_id"),
    )


def _seed_notification(connection: Connection) -> None:
    _insert_rows(
        connection,
        schema="notification",
        table="user_devices",
        rows=[
            {
                "id": 1,
                "user_id": 1,
                "push_token": "demo-fcm-token-user-1",
                "platform": "android",
                "created_at": DEMO_NOW - timedelta(days=7),
                "last_active_at": DEMO_NOW - timedelta(hours=1),
            },
            {
                "id": 2,
                "user_id": 2,
                "push_token": "demo-web-push-token-user-2",
                "platform": "web",
                "created_at": DEMO_NOW - timedelta(days=6),
                "last_active_at": DEMO_NOW - timedelta(hours=2),
            },
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="notification",
        table="notifications",
        rows=[
            {
                "id": 1,
                "user_id": 1,
                "actor_id": 2,
                "post_id": 1,
                "type": "LIKE",
                "read_at": None,
                "created_at": DEMO_NOW - timedelta(hours=4),
            },
            {
                "id": 2,
                "user_id": 1,
                "actor_id": 2,
                "post_id": 1,
                "type": "SAVE",
                "read_at": DEMO_NOW - timedelta(hours=3),
                "created_at": DEMO_NOW - timedelta(hours=5),
            },
            {
                "id": 3,
                "user_id": 2,
                "actor_id": 1,
                "post_id": None,
                "type": "FOLLOW",
                "read_at": None,
                "created_at": DEMO_NOW - timedelta(days=10),
            },
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="notification",
        table="outbox",
        rows=[
            {
                "id": _demo_uuid(4201),
                "type": "NotificationDispatched",
                "version": 1,
                "producer": "notification",
                "occurred_at": DEMO_NOW - timedelta(hours=4),
                "data": json.dumps({"notificationId": 1, "userId": 1}),
                "published_at": DEMO_NOW - timedelta(hours=4),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="notification",
        table="processed_events",
        rows=[
            {
                "consumer": "notification.inbox",
                "event_id": _demo_uuid(3201),
                "processed_at": DEMO_NOW - timedelta(hours=4),
            }
        ],
        conflict_cols=("consumer", "event_id"),
    )


def _seed_discovery(connection: Connection, post_rows: list[dict[str, Any]]) -> None:
    _insert_rows(
        connection,
        schema="discovery",
        table="chat_sessions",
        rows=[
            {
                "id": 1,
                "user_id": 1,
                "context_json": json.dumps({"city": "Hà Nội"}),
                "created_at": DEMO_NOW - timedelta(hours=2),
                "ended_at": None,
            },
            {
                "id": 2,
                "user_id": 2,
                "context_json": json.dumps({"city": "TP. Hồ Chí Minh"}),
                "created_at": DEMO_NOW - timedelta(hours=5),
                "ended_at": DEMO_NOW - timedelta(hours=4),
            },
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="chat_messages",
        rows=[
            {
                "id": 1,
                "session_id": 1,
                "reply_to_id": None,
                "role": "user",
                "content": "Hôm nay ăn gì ở Hoàn Kiếm?",
                "status": "OK",
                "post_draft": None,
                "processing_version": 0,
                "processing_expires_at": None,
                "created_at": DEMO_NOW - timedelta(hours=2),
                "updated_at": DEMO_NOW - timedelta(hours=2),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="chat_messages",
        rows=[
            {
                "id": 2,
                "session_id": 1,
                "reply_to_id": 1,
                "role": "assistant",
                "content": "Bạn có thể thử Phở Gia Truyền Bát Đàn hoặc Bún Chả Hàng Quạt.",
                "status": "OK",
                "post_draft": json.dumps({"dishName": "Phở bò tái chín"}),
                "processing_version": 1,
                "processing_expires_at": None,
                "created_at": DEMO_NOW - timedelta(hours=2) + timedelta(seconds=5),
                "updated_at": DEMO_NOW - timedelta(hours=2) + timedelta(seconds=5),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="trending_runs",
        rows=[
            {
                "id": 1,
                "window_start": DEMO_NOW - timedelta(days=7),
                "window_end": DEMO_NOW,
                "formula_version": "v1",
                "published_at": DEMO_NOW - timedelta(minutes=30),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="trending_post_snapshots",
        rows=[
            {"run_id": 1, "post_id": 1, "score": 9.5},
            {"run_id": 1, "post_id": 2, "score": 8.0},
            {"run_id": 1, "post_id": 3, "score": 7.5},
        ],
        conflict_cols=("run_id", "post_id"),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="trending_dish_snapshots",
        rows=[
            {"run_id": 1, "dish_id": 1, "score": 12.0},
            {"run_id": 1, "dish_id": 2, "score": 10.5},
        ],
        conflict_cols=("run_id", "dish_id"),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="trending_tag_snapshots",
        rows=[
            {"run_id": 1, "tag_id": 1, "score": 15.0},
            {"run_id": 1, "tag_id": 2, "score": 11.0},
        ],
        conflict_cols=("run_id", "tag_id"),
    )

    _insert_rows(
        connection,
        schema="discovery",
        table="rm_dishes",
        rows=[
            {
                "id": dish_id,
                "name": name,
                "name_normalized": normalize_name(name),
                "is_seed": True,
                "updated_at": DEMO_NOW - timedelta(days=20),
            }
            for dish_id, name in _DEMO_DISHES
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="rm_restaurants",
        rows=[
            {
                "id": rest_id,
                "name": name,
                "name_normalized": normalize_name(name),
                "address": address,
                "latitude": lat,
                "longitude": lon,
                "updated_at": DEMO_NOW - timedelta(days=20),
            }
            for rest_id, name, address, lat, lon in _DEMO_RESTAURANTS
        ],
        conflict_cols=("id",),
    )

    dish_by_id = dict(_DEMO_DISHES)
    rest_by_id = {rest_id: name for rest_id, name, _, _, _ in _DEMO_RESTAURANTS}
    tag_by_id = dict(_DEMO_TAGS)
    search_rows = [
        {
            "post_id": post["id"],
            "author_id": post["user_id"],
            "dish_id": post["dish_id"],
            "dish_name": dish_by_id[post["dish_id"]],
            "dish_name_normalized": normalize_name(dish_by_id[post["dish_id"]]),
            "caption": post["caption"],
            "caption_normalized": normalize_name(str(post["caption"])),
            "tags": [tag_by_id[1 + ((int(post["id"]) - 1) % len(_DEMO_TAGS))]],
            "restaurant_id": post["restaurant_id"],
            "restaurant_name": rest_by_id[post["restaurant_id"]],
            "first_image_url": f"/media/{_demo_uuid(int(post['id']))}",
            "is_hidden": post["is_hidden"],
            "created_at": post["created_at"],
            "updated_at": post["updated_at"],
        }
        for post in post_rows
    ]
    _insert_rows(
        connection,
        schema="discovery",
        table="search_documents",
        rows=search_rows,
        conflict_cols=("post_id",),
    )

    _insert_rows(
        connection,
        schema="discovery",
        table="rm_engagement_events",
        rows=[
            {
                "post_id": 1,
                "actor_id": 2,
                "event_type": "LIKE",
                "occurred_at": DEMO_NOW - timedelta(hours=4),
            },
            {
                "post_id": 1,
                "actor_id": 2,
                "event_type": "SAVE",
                "occurred_at": DEMO_NOW - timedelta(hours=5),
            },
        ],
        conflict_cols=("post_id", "actor_id", "event_type"),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="outbox",
        rows=[
            {
                "id": _demo_uuid(5201),
                "type": "TrendingPublished",
                "version": 1,
                "producer": "discovery",
                "occurred_at": DEMO_NOW - timedelta(minutes=30),
                "data": json.dumps({"runId": 1}),
                "published_at": DEMO_NOW - timedelta(minutes=30),
            }
        ],
        conflict_cols=("id",),
    )
    _insert_rows(
        connection,
        schema="discovery",
        table="processed_events",
        rows=[
            {
                "consumer": "discovery.search",
                "event_id": _demo_uuid(2201),
                "processed_at": DEMO_NOW - timedelta(hours=13),
            }
        ],
        conflict_cols=("consumer", "event_id"),
    )


def seed_demo_cluster(
    engine_or_url: Engine | str,
    *,
    reset: bool = False,
    media_root: Path | None = None,
) -> dict[str, dict[str, int]]:
    """Seed deterministic, idempotent demo data directly into the 5 service schemas."""
    owns_engine = isinstance(engine_or_url, str)
    if isinstance(engine_or_url, str):
        parsed = make_url(engine_or_url)
        if parsed.drivername != "postgresql+psycopg":
            raise ValueError("Use postgresql+psycopg (sync Psycopg 3)")
        engine = make_engine(engine_or_url)
    else:
        engine = engine_or_url

    try:
        if reset:
            _require_safe_reset(engine)
        if media_root is not None:
            _write_media_fixtures(media_root)

        with engine.begin() as connection:
            if reset:
                _truncate_all_schemas(connection)
            _seed_identity(connection)
            post_rows = _seed_content(connection)
            _seed_social(connection, post_rows)
            _seed_notification(connection)
            _seed_discovery(connection, post_rows)
            _sync_sequences(connection)
            return _collect_counts(connection)
    finally:
        if owns_engine:
            engine.dispose()


def main() -> None:
    """CLI entrypoint for seeding the 5-schema demo cluster."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="Target PostgreSQL URL (postgresql+psycopg://...). Defaults to DATABASE_URL.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate 5 schemas first (requires *_test DB and ALLOW_TEST_DATABASE_RESET=1).",
    )
    parser.add_argument(
        "--media-root",
        type=Path,
        default=None,
        help="Optional directory to write deterministic PNG fixture files.",
    )
    args = parser.parse_args()
    target_url = args.database_url or database_url()
    summary = seed_demo_cluster(target_url, reset=args.reset, media_root=args.media_root)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
