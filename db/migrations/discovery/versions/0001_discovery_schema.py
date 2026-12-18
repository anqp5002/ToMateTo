"""Discovery service schema: chat, trending, read models, outbox, processed_events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_discovery_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create discovery schema tables, intra-service FKs, and indexes."""
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "context_json",
            pg.JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_chat_sessions"),
        sa.CheckConstraint(
            "jsonb_typeof(context_json) = 'object'",
            name="ck_chat_sessions_context",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= created_at",
            name="ck_chat_sessions_end_time",
        ),
    )
    op.create_index(
        "ix_chat_sessions_owner_cursor",
        "chat_sessions",
        ["user_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("reply_to_id", sa.BigInteger(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("post_draft", pg.JSONB, nullable=True),
        sa.Column(
            "processing_version",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("processing_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_chat_messages"),
        sa.UniqueConstraint("reply_to_id", name="uq_chat_messages_reply_to_id"),
        sa.CheckConstraint("role IN ('user','assistant')", name="ck_chat_messages_role"),
        sa.CheckConstraint(
            "status IN ('PENDING','OK','FAILED','FALLBACK')",
            name="ck_chat_messages_status",
        ),
        sa.CheckConstraint(
            "(role = 'user' AND reply_to_id IS NULL) "
            "OR (role = 'assistant' AND reply_to_id IS NOT NULL)",
            name="ck_chat_messages_reply",
        ),
        sa.CheckConstraint(
            "post_draft IS NULL OR "
            "(jsonb_typeof(post_draft) = 'object' AND role = 'assistant' "
            "AND status IN ('OK','FALLBACK'))",
            name="ck_chat_messages_draft",
        ),
        sa.CheckConstraint(
            "(role = 'user' AND status = 'OK' AND processing_version = 0 "
            "AND processing_expires_at IS NULL) "
            "OR (role = 'assistant' AND processing_version >= 1 "
            "AND ((status = 'PENDING' AND processing_expires_at IS NOT NULL) "
            "OR (status <> 'PENDING' AND processing_expires_at IS NULL)))",
            name="ck_chat_messages_processing",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["chat_sessions.id"],
            name="fk_chat_messages_session_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reply_to_id"],
            ["chat_messages.id"],
            name="fk_chat_messages_reply_to_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_chat_messages_history",
        "chat_messages",
        ["session_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_chat_messages_session_reply",
        "chat_messages",
        ["session_id", "reply_to_id"],
        unique=False,
    )

    op.create_table(
        "trending_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("formula_version", sa.Text(), nullable=False),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_trending_runs"),
        sa.CheckConstraint("window_end > window_start", name="ck_trending_runs_window"),
    )
    op.create_index(
        "ix_trending_runs_published",
        "trending_runs",
        [sa.text("published_at DESC"), sa.text("id DESC")],
        unique=False,
    )

    op.create_table(
        "trending_post_snapshots",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Numeric(), nullable=False),
        sa.PrimaryKeyConstraint("run_id", "post_id", name="pk_trending_post_snapshots"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["trending_runs.id"],
            name="fk_trending_post_snapshots_run_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_trending_post_snapshots_ranking",
        "trending_post_snapshots",
        ["run_id", sa.text("score DESC"), sa.text("post_id DESC")],
        unique=False,
    )

    op.create_table(
        "trending_dish_snapshots",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Numeric(), nullable=False),
        sa.PrimaryKeyConstraint("run_id", "dish_id", name="pk_trending_dish_snapshots"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["trending_runs.id"],
            name="fk_trending_dish_snapshots_run_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_trending_dish_snapshots_ranking",
        "trending_dish_snapshots",
        ["run_id", sa.text("score DESC"), sa.text("dish_id DESC")],
        unique=False,
    )

    op.create_table(
        "trending_tag_snapshots",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("tag_id", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Numeric(), nullable=False),
        sa.PrimaryKeyConstraint("run_id", "tag_id", name="pk_trending_tag_snapshots"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["trending_runs.id"],
            name="fk_trending_tag_snapshots_run_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_trending_tag_snapshots_ranking",
        "trending_tag_snapshots",
        ["run_id", sa.text("score DESC"), sa.text("tag_id DESC")],
        unique=False,
    )

    op.create_table(
        "rm_dishes",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rm_dishes"),
        sa.CheckConstraint(
            "btrim(name) <> '' AND btrim(name_normalized) <> ''",
            name="ck_rm_dishes_name",
        ),
    )
    op.create_index(
        "ix_rm_dishes_name_search",
        "rm_dishes",
        ["name_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name_normalized": "gin_trgm_ops"},
    )

    op.create_table(
        "rm_restaurants",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Double(), nullable=True),
        sa.Column("longitude", sa.Double(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rm_restaurants"),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) "
            "OR (latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_rm_restaurants_coordinates",
        ),
    )
    op.create_index(
        "ix_rm_restaurants_coordinates",
        "rm_restaurants",
        ["latitude", "longitude"],
        unique=False,
    )
    op.create_index(
        "ix_rm_restaurants_name_search",
        "rm_restaurants",
        ["name_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name_normalized": "gin_trgm_ops"},
    )

    op.create_table(
        "search_documents",
        sa.Column("post_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_name", sa.Text(), nullable=False),
        sa.Column("dish_name_normalized", sa.Text(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("caption_normalized", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "tags",
            pg.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("restaurant_id", sa.BigInteger(), nullable=True),
        sa.Column("restaurant_name", sa.Text(), nullable=True),
        sa.Column("first_image_url", sa.Text(), nullable=True),
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("post_id", name="pk_search_documents"),
        sa.CheckConstraint(
            "btrim(dish_name) <> '' AND btrim(dish_name_normalized) <> ''",
            name="ck_search_documents_dish_name",
        ),
    )
    op.create_index(
        "ix_search_documents_active_created",
        "search_documents",
        [sa.text("created_at DESC"), sa.text("post_id DESC")],
        unique=False,
        postgresql_where=sa.text("is_hidden = false"),
    )
    op.create_index("ix_search_documents_author", "search_documents", ["author_id"], unique=False)
    op.create_index(
        "ix_search_documents_restaurant",
        "search_documents",
        ["restaurant_id"],
        unique=False,
    )
    op.create_index(
        "ix_search_documents_dish_trgm",
        "search_documents",
        ["dish_name_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"dish_name_normalized": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_search_documents_caption_trgm",
        "search_documents",
        ["caption_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"caption_normalized": "gin_trgm_ops"},
    )

    op.create_table(
        "rm_engagement_events",
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "post_id",
            "actor_id",
            "event_type",
            name="pk_rm_engagement_events",
        ),
        sa.CheckConstraint("event_type IN ('LIKE', 'SAVE')", name="ck_rm_engagement_events_type"),
    )
    op.create_index(
        "ix_rm_engagement_events_occurred",
        "rm_engagement_events",
        ["occurred_at", "post_id", "event_type"],
        unique=False,
    )

    op.create_table(
        "outbox",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("producer", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("data", pg.JSONB, nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_outbox"),
        sa.CheckConstraint("btrim(type) <> ''", name="ck_outbox_type"),
        sa.CheckConstraint("btrim(producer) <> ''", name="ck_outbox_producer"),
        sa.CheckConstraint("version >= 1", name="ck_outbox_version"),
        sa.CheckConstraint("jsonb_typeof(data) = 'object'", name="ck_outbox_data_object"),
    )
    op.create_index(
        "ix_outbox_unpublished",
        "outbox",
        ["occurred_at", "id"],
        unique=False,
        postgresql_where=sa.text("published_at IS NULL"),
    )

    op.create_table(
        "processed_events",
        sa.Column("consumer", sa.Text(), nullable=False),
        sa.Column("event_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("consumer", "event_id", name="pk_processed_events"),
        sa.CheckConstraint("btrim(consumer) <> ''", name="ck_processed_events_consumer"),
    )


def downgrade() -> None:
    """Drop all discovery schema tables."""
    op.drop_table("processed_events")
    op.drop_table("outbox")
    op.drop_table("rm_engagement_events")
    op.drop_table("search_documents")
    op.drop_table("rm_restaurants")
    op.drop_table("rm_dishes")
    op.drop_table("trending_tag_snapshots")
    op.drop_table("trending_dish_snapshots")
    op.drop_table("trending_post_snapshots")
    op.drop_table("trending_runs")
    op.drop_table("chat_messages")
    op.drop_table("chat_sessions")
