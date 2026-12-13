"""Identity service schema: users, password_resets, revoked_tokens, outbox, processed_events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_identity_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create identity schema tables, intra-service FKs, and indexes."""
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("email_normalized", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("username_normalized", sa.Text(), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column(
            "social_links",
            pg.JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "public_profile_fields",
            pg.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("avatar_media_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("cover_media_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("token_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email_normalized", name="uq_users_email_normalized"),
        sa.UniqueConstraint("username_normalized", name="uq_users_username_normalized"),
        sa.UniqueConstraint("avatar_media_id", name="uq_users_avatar_media_id"),
        sa.UniqueConstraint("cover_media_id", name="uq_users_cover_media_id"),
        sa.CheckConstraint(
            "(username IS NULL) = (username_normalized IS NULL)",
            name="ck_users_username_pair",
        ),
        sa.CheckConstraint("btrim(display_name) <> ''", name="ck_users_display_name"),
        sa.CheckConstraint("jsonb_typeof(social_links) = 'object'", name="ck_users_social_links"),
        sa.CheckConstraint(
            "public_profile_fields <@ "
            "ARRAY['displayName','bio','avatarUrl','coverUrl','city','socialLinks']::text[] "
            "AND array_position(public_profile_fields, NULL) IS NULL",
            name="ck_users_public_fields",
        ),
        sa.CheckConstraint("token_version >= 0", name="ck_users_token_version"),
    )

    op.create_table(
        "password_resets",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("otp_hash", sa.Text(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("otp_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reset_token_hash", sa.Text(), nullable=True),
        sa.Column("reset_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_password_resets"),
        sa.UniqueConstraint("reset_token_hash", name="uq_password_resets_reset_token_hash"),
        sa.CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_password_resets_attempts"),
        sa.CheckConstraint("otp_expires_at > created_at", name="ck_password_resets_otp_time"),
        sa.CheckConstraint(
            "(verified_at IS NULL AND reset_token_hash IS NULL AND reset_expires_at IS NULL) "
            "OR (verified_at IS NOT NULL AND reset_token_hash IS NOT NULL "
            "AND reset_expires_at IS NOT NULL)",
            name="ck_password_resets_grant_fields",
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR verified_at IS NOT NULL",
            name="ck_password_resets_consumed",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_password_resets_user_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "uq_password_resets_open_user",
        "password_resets",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("invalidated_at IS NULL AND consumed_at IS NULL"),
    )

    op.create_table(
        "revoked_tokens",
        sa.Column("jti", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "revoked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("jti", name="pk_revoked_tokens"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_revoked_tokens_user_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_revoked_tokens_expiry", "revoked_tokens", ["expires_at"], unique=False)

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
    """Drop all identity schema tables."""
    op.drop_table("processed_events")
    op.drop_table("outbox")
    op.drop_table("revoked_tokens")
    op.drop_table("password_resets")
    op.drop_table("users")
