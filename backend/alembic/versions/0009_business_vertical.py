"""business vertical: which feeds a posting belongs to, and who it is for

postings.verticals: derived from roles, list and employer
(sources/verticals.py), multi-valued because a posting can be in both
feeds. Existing rows are all from tech lists, so they start as tech, plus
business where a role already sits in both (data analytics, product, quant);
the next ingest and dedupe derive the rest.

postings.class_of, early_insight, apply_deadline: who a posting is for and
when it closes, where a list says.

profiles.verticals: which feeds a student wants. Everyone so far signed up
for tech.

profile_interests' role check widens to the business families.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-15 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TECH_ROLES = (
    "software", "ai_ml_data", "data_analytics", "hardware", "quant", "product_management",
    "program_management", "solutions_architecture", "security", "infra_devops", "design_ux",
    "it_support", "tech_consulting", "research",
)  # fmt: skip
_BUSINESS_ROLES = (
    "ib_mna", "private_capital", "equity_research", "asset_wealth_mgmt", "actuarial_insurance",
    "real_estate", "accounting_audit_tax", "corporate_finance_fpa", "risk_analytics",
    "business_systems", "supply_chain_ops", "human_resources", "marketing_brand",
    "sales_bizdev", "consulting_strategy",
)  # fmt: skip


def _role_check(roles: tuple[str, ...]) -> str:
    return "role IN (" + ", ".join(f"'{r}'" for r in roles) + ")"


def upgrade() -> None:
    op.add_column(
        "postings",
        sa.Column(
            "verticals",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column("postings", sa.Column("class_of", postgresql.ARRAY(sa.Integer()), nullable=True))
    op.add_column(
        "postings",
        sa.Column("early_insight", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("postings", sa.Column("apply_deadline", sa.Date(), nullable=True))
    op.execute(
        "UPDATE postings SET verticals = CASE "
        "WHEN roles && ARRAY['data_analytics', 'product_management', 'quant']::text[] "
        "THEN ARRAY['tech', 'business']::text[] ELSE ARRAY['tech']::text[] END"
    )
    op.create_index(
        "ix_postings_verticals", "postings", ["verticals"], postgresql_using="gin"
    )
    op.create_index("ix_postings_class_of", "postings", ["class_of"], postgresql_using="gin")

    op.add_column(
        "profiles",
        sa.Column(
            "verticals",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{tech}'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_profiles_verticals",
        "profiles",
        "cardinality(verticals) >= 1 AND verticals <@ ARRAY['tech', 'business']::text[]",
    )

    op.drop_constraint("ck_profile_interests_role", "profile_interests", type_="check")
    op.create_check_constraint(
        "ck_profile_interests_role",
        "profile_interests",
        _role_check(_TECH_ROLES + _BUSINESS_ROLES),
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM profile_interests WHERE role IN ("
        + ", ".join(f"'{r}'" for r in _BUSINESS_ROLES)
        + ")"
    )
    op.drop_constraint("ck_profile_interests_role", "profile_interests", type_="check")
    op.create_check_constraint(
        "ck_profile_interests_role", "profile_interests", _role_check(_TECH_ROLES)
    )
    op.drop_constraint("ck_profiles_verticals", "profiles", type_="check")
    op.drop_column("profiles", "verticals")
    op.drop_index("ix_postings_class_of", table_name="postings")
    op.drop_index("ix_postings_verticals", table_name="postings")
    op.drop_column("postings", "apply_deadline")
    op.drop_column("postings", "early_insight")
    op.drop_column("postings", "class_of")
    op.drop_column("postings", "verticals")
