"""Store the chosen username until registration OTP verification."""

from pathlib import Path

from alembic import context, op

revision = "841850a1fb21"
down_revision = "f8c18d459011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    script = Path(__file__).with_name("0003_registration_username.sql").read_text(encoding="utf-8")
    if context.is_offline_mode():
        op.execute(script)
    else:
        op.get_bind().exec_driver_sql(script)


def downgrade() -> None:
    op.drop_column("pending_registrations", "username")
