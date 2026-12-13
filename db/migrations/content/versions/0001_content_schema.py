"""Content service schema: media, catalog, posts, profile_media_grants, outbox."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_content_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create content schema tables, intra-service FKs, and indexes."""
    op.create_table(
        "media_assets",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("input_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("stored_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_media_assets"),
        sa.UniqueConstraint(
            "provider",
            "storage_key",
            name="uq_media_assets_provider_storage_key",
        ),
        sa.CheckConstraint(
            "purpose IN ('POST','AVATAR','COVER')",
            name="ck_media_assets_purpose",
        ),
        sa.CheckConstraint(
            "state IN ('PENDING','ATTACHED','DELETE_PENDING','DELETED')",
            name="ck_media_assets_state",
        ),
        sa.CheckConstraint(
            "input_size_bytes > 0 AND stored_size_bytes > 0",
            name="ck_media_assets_size",
        ),
        sa.CheckConstraint(
            "mime_type IN ('image/jpeg','image/png','image/webp')",
            name="ck_media_assets_mime",
        ),
        sa.CheckConstraint(
            "width BETWEEN 1 AND 1600 AND height BETWEEN 1 AND 1600",
            name="ck_media_assets_dimensions",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_media_assets_expiry"),
        sa.CheckConstraint(
            "(state = 'PENDING' AND consumed_at IS NULL AND deleted_at IS NULL) "
            "OR (state = 'ATTACHED' AND consumed_at IS NOT NULL AND deleted_at IS NULL) "
            "OR (state = 'DELETE_PENDING' AND deleted_at IS NULL) "
            "OR (state = 'DELETED' AND deleted_at IS NOT NULL)",
            name="ck_media_assets_lifecycle",
        ),
    )
    op.create_index(
        "ix_media_assets_state_expiry",
        "media_assets",
        ["state", "expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_media_assets_owner_created",
        "media_assets",
        ["owner_id", "created_at", "id"],
        unique=False,
    )

    op.create_table(
        "dishes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column("is_seed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dishes"),
        sa.UniqueConstraint("name_normalized", name="uq_dishes_name_normalized"),
        sa.CheckConstraint(
            "btrim(name) <> '' AND btrim(name_normalized) <> ''",
            name="ck_dishes_name",
        ),
    )
    op.create_index(
        "ix_dishes_name_search",
        "dishes",
        ["name_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name_normalized": "gin_trgm_ops"},
    )

    op.create_table(
        "restaurants",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Double(), nullable=True),
        sa.Column("longitude", sa.Double(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_restaurants"),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) "
            "OR (latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_restaurants_coordinates",
        ),
    )
    op.create_index(
        "ix_restaurants_coordinates",
        "restaurants",
        ["latitude", "longitude"],
        unique=False,
    )
    op.create_index(
        "ix_restaurants_name_search",
        "restaurants",
        ["name_normalized"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name_normalized": "gin_trgm_ops"},
    )

    op.create_table(
        "tags",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tags"),
        sa.UniqueConstraint("name_normalized", name="uq_tags_name_normalized"),
        sa.CheckConstraint(
            "btrim(name) <> '' AND btrim(name_normalized) <> ''",
            name="ck_tags_name",
        ),
    )

    op.create_table(
        "posts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("restaurant_id", sa.BigInteger(), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("feeling", sa.Text(), nullable=True),
        sa.Column("location_name", sa.Text(), nullable=True),
        sa.Column("location_address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Double(), nullable=True),
        sa.Column("longitude", sa.Double(), nullable=True),
        sa.Column("price_range", sa.Text(), nullable=True),
        sa.Column(
            "recipe_ingredients",
            pg.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "recipe_steps",
            pg.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name="pk_posts"),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) "
            "OR (latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_posts_coordinates",
        ),
        sa.CheckConstraint(
            "price_range IN ('UNDER_50K','FROM_50K_TO_100K','FROM_100K_TO_200K','ABOVE_200K')",
            name="ck_posts_price_range",
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"],
            ["dishes.id"],
            name="fk_posts_dish_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name="fk_posts_restaurant_id",
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_posts_feed",
        "posts",
        [sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("is_hidden = false"),
    )
    op.create_index(
        "ix_posts_author",
        "posts",
        ["user_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_posts_dish",
        "posts",
        ["dish_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.create_index("ix_posts_restaurant", "posts", ["restaurant_id"], unique=False)

    op.create_table(
        "post_images",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("media_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_post_images"),
        sa.UniqueConstraint("media_id", name="uq_post_images_media_id"),
        sa.UniqueConstraint(
            "post_id",
            "position",
            name="uq_post_images_post_id_position",
            deferrable=True,
            initially="IMMEDIATE",
        ),
        sa.CheckConstraint("position >= 0", name="ck_post_images_position"),
        sa.ForeignKeyConstraint(
            ["post_id"],
            ["posts.id"],
            name="fk_post_images_post_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media_assets.id"],
            name="fk_post_images_media_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )

    op.create_table(
        "post_tags",
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("tag_id", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("post_id", "tag_id", name="pk_post_tags"),
        sa.ForeignKeyConstraint(
            ["post_id"],
            ["posts.id"],
            name="fk_post_tags_post_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["tags.id"],
            name="fk_post_tags_tag_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_post_tags_tag_post", "post_tags", ["tag_id", "post_id"], unique=False)

    op.create_table(
        "media_cleanup_jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("media_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_media_cleanup_jobs"),
        sa.UniqueConstraint("media_id", name="uq_media_cleanup_jobs_media_id"),
        sa.CheckConstraint("attempts >= 0", name="ck_media_cleanup_jobs_attempts"),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media_assets.id"],
            name="fk_media_cleanup_jobs_media_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_media_cleanup_jobs_pending",
        "media_cleanup_jobs",
        ["next_attempt_at", "id"],
        unique=False,
        postgresql_where=sa.text("completed_at IS NULL"),
    )

    op.create_table(
        "profile_media_grants",
        sa.Column("media_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("media_id", name="pk_profile_media_grants"),
        sa.CheckConstraint(
            "purpose IN ('AVATAR', 'COVER')",
            name="ck_profile_media_grants_purpose",
        ),
    )
    op.create_index(
        "ix_profile_media_grants_user",
        "profile_media_grants",
        ["user_id", "purpose"],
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
    """Drop all content schema tables."""
    op.drop_table("processed_events")
    op.drop_table("outbox")
    op.drop_table("profile_media_grants")
    op.drop_table("media_cleanup_jobs")
    op.drop_table("post_tags")
    op.drop_table("post_images")
    op.drop_table("posts")
    op.drop_table("tags")
    op.drop_table("restaurants")
    op.drop_table("dishes")
    op.drop_table("media_assets")
