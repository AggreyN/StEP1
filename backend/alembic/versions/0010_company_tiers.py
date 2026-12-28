"""company size: headcount, a size band and an industry on companies

companies.employee_count, tier, industry, wikidata_id: public facts, filled
by the nightly enrichment job (services/company_tiers.py) from a seed file
and Wikidata. tier is derived from employee_count by one rule; NULL means no
size on record, which is an answer and not an error.

companies.enriched_at: when the job last settled this row, found or not. The
job's work queue reads it.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-24 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("employee_count", sa.Integer(), nullable=True))
    op.add_column("companies", sa.Column("tier", sa.String(16), nullable=True))
    op.add_column("companies", sa.Column("industry", sa.String(120), nullable=True))
    op.add_column("companies", sa.Column("wikidata_id", sa.String(16), nullable=True))
    op.add_column("companies", sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_companies_tier",
        "companies",
        "tier IS NULL OR tier IN ('mega', 'large', 'mid', 'small')",
    )
    # The enrichment job's work queue, and list_top_employers' sort.
    op.create_index("ix_companies_enriched_at", "companies", ["enriched_at"])
    op.create_index("ix_companies_employee_count", "companies", ["employee_count"])


def downgrade() -> None:
    op.drop_index("ix_companies_employee_count", table_name="companies")
    op.drop_index("ix_companies_enriched_at", table_name="companies")
    op.drop_constraint("ck_companies_tier", "companies", type_="check")
    for column in ("enriched_at", "wikidata_id", "industry", "tier", "employee_count"):
        op.drop_column("companies", column)
