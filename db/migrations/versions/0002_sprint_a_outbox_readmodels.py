"""Sprint A: outbox, processed_events, and per-service read models with backfill."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002_sprint_a"
down_revision = "e0c5233f8e90"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
            "purpose IN ('AVATAR', 'COVER')", name="ck_profile_media_grants_purpose"
        ),
    )
    op.create_index(
        "ix_profile_media_grants_user",
        "profile_media_grants",
        ["user_id", "purpose"],
        unique=False,
    )

    op.create_table(
        "author_posts",
        sa.Column("post_id", sa.BigInteger(), nullable=False),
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
        "rm_dishes",
        sa.Column("id", sa.BigInteger(), nullable=False),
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
            "btrim(name) <> '' AND btrim(name_normalized) <> ''", name="ck_rm_dishes_name"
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
        sa.Column("id", sa.BigInteger(), nullable=False),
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
            (
                "(latitude IS NULL AND longitude IS NULL) OR (latitude IS NOT NULL AND "
                "longitude IS NOT NULL AND latitude BETWEEN -90 AND 90 AND longitude "
                "BETWEEN -180 AND 180)"
            ),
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
        sa.Column("post_id", sa.BigInteger(), nullable=False),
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
        "ix_search_documents_restaurant", "search_documents", ["restaurant_id"], unique=False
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
            "post_id", "actor_id", "event_type", name="pk_rm_engagement_events"
        ),
        sa.CheckConstraint("event_type IN ('LIKE', 'SAVE')", name="ck_rm_engagement_events_type"),
    )
    op.create_index(
        "ix_rm_engagement_events_occurred",
        "rm_engagement_events",
        ["occurred_at", "post_id", "event_type"],
        unique=False,
    )

    # Backfill read models from existing tables so behavior is preserved immediately.
    op.execute(
        """
        INSERT INTO profile_media_grants (media_id, user_id, purpose, is_public, updated_at)
        SELECT
            u.avatar_media_id,
            u.id,
            'AVATAR',
            (u.is_active AND 'avatarUrl' = ANY(u.public_profile_fields)),
            u.updated_at
        FROM users u
        WHERE u.avatar_media_id IS NOT NULL
        ON CONFLICT (media_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO profile_media_grants (media_id, user_id, purpose, is_public, updated_at)
        SELECT
            u.cover_media_id,
            u.id,
            'COVER',
            (u.is_active AND 'coverUrl' = ANY(u.public_profile_fields)),
            u.updated_at
        FROM users u
        WHERE u.cover_media_id IS NOT NULL
        ON CONFLICT (media_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO author_posts (
            post_id, author_id, dish_id, dish_name, caption,
            first_image_url, is_hidden, created_at, updated_at
        )
        SELECT
            p.id,
            p.user_id,
            p.dish_id,
            d.name,
            p.caption,
            (
                SELECT ma.url
                FROM post_images pi
                JOIN media_assets ma ON ma.id = pi.media_id
                WHERE pi.post_id = p.id
                ORDER BY pi.position ASC, pi.id ASC
                LIMIT 1
            ),
            p.is_hidden,
            p.created_at,
            p.updated_at
        FROM posts p
        JOIN dishes d ON d.id = p.dish_id
        ON CONFLICT (post_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO rm_dishes (id, name, name_normalized, updated_at)
        SELECT id, name, name_normalized, created_at
        FROM dishes
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO rm_restaurants (
            id, name, name_normalized, address, latitude, longitude, updated_at
        )
        SELECT id, name, name_normalized, address, latitude, longitude, created_at
        FROM restaurants
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO search_documents (
            post_id, author_id, dish_id, dish_name, dish_name_normalized,
            caption, caption_normalized, tags, restaurant_id, restaurant_name,
            first_image_url, is_hidden, created_at, updated_at
        )
        SELECT
            p.id,
            p.user_id,
            p.dish_id,
            d.name,
            d.name_normalized,
            p.caption,
            lower(
                public.unaccent(
                    btrim(
                        regexp_replace(
                            normalize(coalesce(p.caption, ''), NFC), '[[:space:]]+', ' ', 'g'
                        )
                    )
                )
            ),
            coalesce(
                (
                    SELECT array_agg(t.name ORDER BY t.id)
                    FROM post_tags pt
                    JOIN tags t ON t.id = pt.tag_id
                    WHERE pt.post_id = p.id
                ),
                ARRAY[]::text[]
            ),
            r.id,
            r.name,
            (
                SELECT ma.url
                FROM post_images pi
                JOIN media_assets ma ON ma.id = pi.media_id
                WHERE pi.post_id = p.id
                ORDER BY pi.position ASC, pi.id ASC
                LIMIT 1
            ),
            p.is_hidden,
            p.created_at,
            p.updated_at
        FROM posts p
        JOIN dishes d ON d.id = p.dish_id
        LEFT JOIN restaurants r ON r.id = p.restaurant_id
        ON CONFLICT (post_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO rm_engagement_events (post_id, actor_id, event_type, occurred_at)
        SELECT post_id, user_id, 'LIKE', created_at
        FROM likes
        ON CONFLICT (post_id, actor_id, event_type) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO rm_engagement_events (post_id, actor_id, event_type, occurred_at)
        SELECT ci.post_id, c.user_id, 'SAVE', min(ci.added_at)
        FROM collection_items ci
        JOIN collections c ON c.id = ci.collection_id
        GROUP BY ci.post_id, c.user_id
        ON CONFLICT (post_id, actor_id, event_type) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("rm_engagement_events")
    op.drop_table("search_documents")
    op.drop_table("rm_restaurants")
    op.drop_table("rm_dishes")
    op.drop_table("author_posts")
    op.drop_table("profile_media_grants")
    op.drop_table("processed_events")
    op.drop_table("outbox")
