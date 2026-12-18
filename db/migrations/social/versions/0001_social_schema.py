"""Social service schema: likes, follows, collections, reports, blocks, author_posts, outbox."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_social_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create social schema tables, intra-service FKs, and indexes."""
    op.create_table(
        "likes",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", "post_id", name="pk_likes"),
    )
    op.create_index(
        "ix_likes_post_created",
        "likes",
        ["post_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "follows",
        sa.Column("follower_id", sa.BigInteger(), nullable=False),
        sa.Column("followee_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("follower_id", "followee_id", name="pk_follows"),
        sa.CheckConstraint("follower_id <> followee_id", name="ck_follows_not_self"),
    )
    op.create_index(
        "ix_follows_followee",
        "follows",
        ["followee_id", "created_at", "follower_id"],
        unique=False,
    )

    op.create_table(
        "collections",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collections"),
        sa.UniqueConstraint(
            "user_id",
            "name_normalized",
            name="uq_collections_user_id_name_normalized",
        ),
        sa.CheckConstraint(
            "btrim(name) <> '' AND btrim(name_normalized) <> ''",
            name="ck_collections_name",
        ),
    )
    op.create_index(
        "uq_collections_one_default",
        "collections",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )
    op.create_index(
        "ix_collections_owner_created",
        "collections",
        ["user_id", "created_at", "id"],
        unique=False,
    )

    op.create_table(
        "collection_items",
        sa.Column("collection_id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("collection_id", "post_id", name="pk_collection_items"),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["collections.id"],
            name="fk_collection_items_collection_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_collection_items_post", "collection_items", ["post_id"], unique=False)
    op.create_index(
        "ix_collection_items_cursor",
        "collection_items",
        ["collection_id", sa.text("added_at DESC"), sa.text("post_id DESC")],
        unique=False,
    )

    op.create_table(
        "reports",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("reporter_id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=True),
        sa.Column("original_post_id", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_snapshot", pg.JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reports"),
        sa.UniqueConstraint(
            "reporter_id",
            "original_post_id",
            name="uq_reports_reporter_id_original_post_id",
        ),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_reports_reason"),
        sa.CheckConstraint(
            "jsonb_typeof(evidence_snapshot) = 'object'",
            name="ck_reports_snapshot",
        ),
        sa.CheckConstraint(
            "post_id IS NULL OR post_id = original_post_id",
            name="ck_reports_original_post",
        ),
    )
    op.create_index("ix_reports_post", "reports", ["post_id"], unique=False)

    op.create_table(
        "user_blocks",
        sa.Column("blocker_id", sa.BigInteger(), nullable=False),
        sa.Column("blocked_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("blocker_id", "blocked_id", name="pk_user_blocks"),
        sa.CheckConstraint("blocker_id <> blocked_id", name="ck_user_blocks_not_self"),
    )

    op.create_table(
        "author_posts",
        sa.Column("post_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_name", sa.Text(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("first_image_url", sa.Text(), nullable=True),
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("post_id", name="pk_author_posts"),
        sa.CheckConstraint("btrim(dish_name) <> ''", name="ck_author_posts_dish_name"),
    )
    op.create_index(
        "ix_author_posts_author_created",
        "author_posts",
        ["author_id", sa.text("created_at DESC"), sa.text("post_id DESC")],
        unique=False,
        postgresql_where=sa.text("is_hidden = false"),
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
    """Drop all social schema tables."""
    op.drop_table("processed_events")
    op.drop_table("outbox")
    op.drop_table("author_posts")
    op.drop_table("user_blocks")
    op.drop_table("reports")
    op.drop_table("collection_items")
    op.drop_table("collections")
    op.drop_table("follows")
    op.drop_table("likes")
