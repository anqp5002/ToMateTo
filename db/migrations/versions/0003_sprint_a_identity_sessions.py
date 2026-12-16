"""Add pending registrations and rotating sessions to the Sprint A database."""

from pathlib import Path

from alembic import op

revision = "0003_sprint_a_identity_sessions"
down_revision = "0002_sprint_a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    op.drop_table("refresh_sessions")
    op.drop_table("pending_registrations")
