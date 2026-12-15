"""Which feeds a posting is in: derived from its roles, its list and, for a
title nothing recognises, its employer. And the business rules never take
anything away from what the validated tech rules say."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.sources import roles
from app.sources.backfill import ALL_SOURCES, SOURCES
from app.sources.coawp import CoawpSource
from app.sources.table_sources import JOBRIGHT_BUSINESS_SOURCES
from app.sources.verticals import BUSINESS_EMPLOYERS, derive

FIXTURES = Path(__file__).parent / "fixtures"


def test_every_role_says_which_feeds_it_is_in():
    assert set(roles.ROLE_VERTICALS) == set(roles.ROLE_LABELS)
    assert all(set(v) <= set(roles.VERTICALS) for v in roles.ROLE_VERTICALS.values())
    assert roles.ROLE_VERTICALS[roles.OTHER] == ()


def test_derivation_is_a_plain_union():
    assert derive(["software"]) == ["tech"]
    assert derive(["ib_mna"]) == ["business"]
    assert derive(["software", "ib_mna"]) == ["tech", "business"]
    assert derive(["data_analytics"]) == ["tech", "business"]
    assert derive(["other"], source_verticals=("business",)) == ["business"]
    assert derive(["software"], source_verticals=("business",)) == ["tech", "business"]
    assert derive(["other"]) == []
    # Order is always tech, business, whatever order things were found in.
    assert derive(["ib_mna", "software"]) == ["tech", "business"]


def test_a_bi_analyst_at_goldman_is_in_both_feeds():
    found = roles.classify("Business Intelligence Analyst Intern")
    assert derive(found, source_verticals=("tech",), company_name="Goldman Sachs") == [
        "tech",
        "business",
    ]


def test_the_employer_decides_only_when_the_title_cannot():
    # Nothing in "Summer Analyst" names a field; the bank does.
    assert roles.classify("Summer Analyst") == ["other"]
    assert derive(["other"], company_name="Goldman Sachs, Inc.") == ["business"]
    assert derive(["other"], company_name="J.P. Morgan") == ["business"]
    # A software engineer at a bank is a tech posting, not a business one.
    assert derive(["software"], company_name="Goldman Sachs") == ["tech"]
    # An employer not on the list adds nothing.
    assert derive(["other"], company_name="Acme Robotics") == []


def test_employer_names_are_matched_as_ingest_keys_them():
    # "& Company" is stripped by normalize_company; the list is keyed the same way.
    assert "mckinsey and" in BUSINESS_EMPLOYERS
    assert derive(["other"], company_name="McKinsey & Company") == ["business"]


def test_lists_say_their_own_feeds():
    assert SOURCES["simplify"]().verticals_for("Software") == ("tech",)
    for cls in JOBRIGHT_BUSINESS_SOURCES:
        assert cls().verticals_for(cls.category) == ("business",)
        assert cls.via == "Jobright"
    assert CoawpSource().verticals_for("accounting") == ("business",)
    assert CoawpSource().verticals_for("software_engineering") == ("tech",)
    assert CoawpSource().verticals_for("engineering") == ()
    assert CoawpSource.via is None  # links straight to the employer


def test_switched_off_lists_are_still_known():
    """A list turned off still names the verticals of the rows it wrote."""
    assert {"zapply", "sifter"} <= set(ALL_SOURCES)
    assert "sifter" not in SOURCES and "zapply" not in SOURCES


def _tech_only(title: str, category: str | None) -> list[str]:
    """What the classifier said before the business families existed."""
    hits = [role for role, pat in roles._COMPILED if pat.search(title)]
    if hits:
        return hits[:3]
    fallback = roles._CATEGORY_FALLBACK.get((category or "").strip().lower())
    return [fallback or roles.OTHER]


def _corpus() -> list[tuple[str, str | None]]:
    titles = [
        (t["title"], t["category"]) for t in json.loads((FIXTURES / "titles.json").read_text())
    ]
    rows = json.loads((FIXTURES / "simplify_sample.json").read_text())
    return titles + [(r["title"], r.get("category")) for r in rows]


@pytest.mark.parametrize("title,category", _corpus())
def test_business_rules_never_take_a_tech_role_away(title, category):
    before = [r for r in _tech_only(title, category) if r != roles.OTHER]
    after = roles.classify(title, category)
    assert set(before) <= set(after), (title, before, after)


@pytest.mark.parametrize(
    "title,expected",
    [
        # Tech roles keep their order and lead; business fills what is left.
        ("Software Engineer Intern - Global Payment - Compliance", ["software", "risk_analytics"]),
        ("Machine Learning Engineer Intern - Supply Chain",
         ["ai_ml_data", "software", "supply_chain_ops"]),
        ("Marketing Analytics Intern", ["data_analytics", "marketing_brand"]),
        # Nothing tech in the title: business leads.
        ("Investment Banking Strategy Summer Analyst", ["ib_mna"]),
        ("Corporate Strategy Intern", ["consulting_strategy"]),
        ("Accounting Intern", ["accounting_audit_tax"]),
        ("Private Equity Analyst Intern", ["private_capital"]),
        # Equity research is not R&D, so the general research family steps aside.
        ("Equity Research Intern", ["equity_research"]),
        # Team names that only look like business families.
        ("Quality Assurance Engineer Intern", ["software"]),
        ("Research Scientist Intern - Global Frontier Tech Recruitment Program", ["ai_ml_data"]),
        ("Quantitative Strategy Developer Intern", ["quant", "software"]),
    ],
)  # fmt: skip
def test_business_families_on_real_titles(title, expected):
    assert roles.classify(title) == expected


def test_a_lists_category_still_counts_when_a_business_rule_leads():
    # A Simplify "Quant" posting titled for risk is risk first, and quant still.
    assert roles.classify("Model Risk Management Intern", "Quant") == ["risk_analytics", "quant"]
