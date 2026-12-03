"""weekly digest opt-in and send ledger

profiles.weekly_digest_opt_in: off by default, flipped from account settings.
profiles.weekly_digest_sent_at: when this user's last digest went out, so the
scheduler decides who is due the same way ingest decides which source is due:
off the ledger, not a timer.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-27 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column(
            "weekly_digest_opt_in", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "profiles", sa.Column("weekly_digest_sent_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("profiles", "weekly_digest_sent_at")
    op.drop_column("profiles", "weekly_digest_opt_in")
