"""Keep the seed catalog on the Discovery side of the service boundary."""

import sqlalchemy as sa
from alembic import op

revision = "0002_discovery_seeds"
down_revision = "0001_discovery_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rm_dishes", sa.Column("is_seed", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("rm_dishes", "is_seed")
