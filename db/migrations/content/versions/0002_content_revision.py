"""Add content_revision column to posts for taste source freshness & invalidation (D2)."""

import sqlalchemy as sa
from alembic import op

revision = "0002_content_revision"
down_revision = "0001_content_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add positive content_revision counter to content.posts."""
    op.add_column(
        "posts",
        sa.Column(
            "content_revision",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_posts_content_revision",
        "posts",
        "content_revision >= 1",
    )


def downgrade() -> None:
    """Remove content_revision column from content.posts."""
    op.drop_constraint("ck_posts_content_revision", "posts", type_="check")
    op.drop_column("posts", "content_revision")
