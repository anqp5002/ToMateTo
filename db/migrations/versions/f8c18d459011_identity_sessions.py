"""Add pending email verification and rotating refresh credentials."""

from pathlib import Path

from alembic import context, op

revision = "f8c18d459011"
down_revision = "e0c5233f8e90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    script = Path(__file__).with_name("0002_identity_sessions.sql").read_text(encoding="utf-8")
    if context.is_offline_mode():
        op.execute(script)
    else:
        op.get_bind().exec_driver_sql(script)


def downgrade() -> None:
    op.drop_table("refresh_sessions")
    op.drop_table("pending_registrations")
