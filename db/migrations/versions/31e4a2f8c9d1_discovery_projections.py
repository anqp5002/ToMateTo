"""Add Sprint A's Discovery projection tables alongside the core schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "31e4a2f8c9d1"
down_revision = "2c30f7f51e65"
branch_labels = None
depends_on = None

SCHEMA = "public"


def _event_columns() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "search_documents",
        sa.Column("post_id", sa.BigInteger(), primary_key=True),
        sa.Column("author_id", sa.BigInteger()),
        sa.Column("dish_name", sa.Text()),
        sa.Column("caption", sa.Text()),
        sa.Column("restaurant_id", sa.BigInteger()),
        sa.Column("first_image_url", sa.Text()),
        sa.Column("tags", JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("is_hidden", sa.Boolean(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        *_event_columns(),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_public_search_documents_author_id", "search_documents", ["author_id"], schema=SCHEMA
    )
    op.create_table(
        "search_profiles",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("display_name", sa.Text()),
        sa.Column("avatar_url", sa.Text()),
        sa.Column("public_fields", JSONB()),
        sa.Column("is_deactivated", sa.Boolean(), nullable=False),
        *_event_columns(),
        schema=SCHEMA,
    )
    op.create_table(
        "search_blocks",
        sa.Column("blocker_id", sa.BigInteger(), primary_key=True),
        sa.Column("blocked_id", sa.BigInteger(), primary_key=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        *_event_columns(),
        schema=SCHEMA,
    )
    op.create_table(
        "search_post_likes",
        sa.Column("post_id", sa.BigInteger(), primary_key=True),
        sa.Column("liker_id", sa.BigInteger(), primary_key=True),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        *_event_columns(),
        schema=SCHEMA,
    )


def downgrade() -> None:
    for table in (
        "search_post_likes",
        "search_blocks",
        "search_profiles",
        "search_documents",
    ):
        op.drop_table(table, schema=SCHEMA)
