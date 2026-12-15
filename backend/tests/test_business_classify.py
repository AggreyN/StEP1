"""Business titles, from real coawp and jobright postings. For coawp the
list's own category leads (sources/coawp.py): its business categories say
more than any title rule can about "Summer Analyst" or "Associate Intern"."""

from __future__ import annotations

import pytest

from app.sources import coawp, roles

# (title, coawp category, the family it must lead with). Real titles.
CATEGORY_LEADS = [
    ("Summer Analyst Program – Capital Markets", "capital_markets", "ib_mna"),
    ("Summer Analyst Program – Investment Banking, Consumer", "capital_markets", "ib_mna"),
    ("Staff Accountant, Intern", "accounting", "accounting_audit_tax"),
    ("Audit Assurance Intern", "accounting", "accounting_audit_tax"),
    ("Tax Intern - Summer 2027", "accounting", "accounting_audit_tax"),
    ("CVM Group Budgets & Data, Intern", "corporate_finance", "corporate_finance_fpa"),
    ("Treasury Analyst Intern", "corporate_finance", "corporate_finance_fpa"),
    ("Investment Management, Intern", "investments", "asset_wealth_mgmt"),
    ("Eaton Partners Project Management/Execution Summer Analyst", "investments",
     "asset_wealth_mgmt"),
    ("HR Data Risk Governance, Intern", "risk_compliance", "risk_analytics"),
    ("Compliance Intern", "risk_compliance", "risk_analytics"),
    ("Underwriting, Intern", "actuarial_insurance", "actuarial_insurance"),
    ("Actuarial Intern", "actuarial_insurance", "actuarial_insurance"),
    ("Summer Energy Associate", "consulting_strategy", "consulting_strategy"),
    ("Business Analyst Intern", "consulting_strategy", "consulting_strategy"),
    ("Campaigns Support, Intern", "marketing_communications", "marketing_brand"),
    ("Influencer Marketing – Vertical Program, Intern", "marketing_communications",
     "marketing_brand"),
    ("Sales – Go-To-Market Team, Intern", "sales_business_development", "sales_bizdev"),
    ("Partnerships Intern", "sales_business_development", "sales_bizdev"),
    ("Justice, Equity, Diversity & Inclusion (JEDI), Intern", "human_resources", "human_resources"),
    ("Talent Acquisition Intern", "human_resources", "human_resources"),
    ("Operational Support Specialist, Intern", "business_operations", "supply_chain_ops"),
    ("Procurement Intern", "business_operations", "supply_chain_ops"),
    ("Quantitative Developer, Intern", "quantitative_finance", "quant"),
    ("Pharmacy Analytics, Intern", "data_analytics", "data_analytics"),
    ("Member of Technical Staff – Post-Training, Intern", "ai_ml", "ai_ml_data"),
    ("Research, Intern", "cybersecurity", "security"),
    ("Software Engineering – Connected Systems, Intern", "software_engineering", "software"),
]  # fmt: skip


@pytest.mark.parametrize("title,category,lead", CATEGORY_LEADS)
def test_the_category_leads(title, category, lead):
    found = coawp.classify(title, category)
    assert found[0] == lead
    assert len(found) <= 3 and len(set(found)) == len(found)


@pytest.mark.parametrize(
    "title,category,lead,title_alone",
    [
        # Where the title rules and coawp disagree, coawp's category wins.
        ("Eaton Partners Project Management/Execution Summer Analyst", "investments",
         "asset_wealth_mgmt", "program_management"),
        ("Member of Technical Staff – Post-Training, Intern", "ai_ml", "ai_ml_data", "software"),
        ("Summer Energy Associate", "consulting_strategy", "consulting_strategy", "other"),
        ("Research, Intern", "cybersecurity", "security", "other"),
    ],
)  # fmt: skip
def test_the_category_beats_the_title_rules_where_they_disagree(title, category, lead, title_alone):
    assert roles.classify(title)[0] == title_alone
    assert coawp.classify(title, category)[0] == lead
    # The title's own finding is kept after it, when it found one.
    if title_alone != roles.OTHER:
        assert title_alone in coawp.classify(title, category)


@pytest.mark.parametrize(
    "title,category,expected",
    [
        # "Engineer" means software only in a software list. In coawp's
        # general engineering category it has to say so.
        ("Civil Engineering, Co-op", "engineering", ["other"]),
        ("Mechanical Engineering Intern", "engineering", ["hardware"]),
        ("Electrical Engineering, Intern", "engineering", ["hardware"]),
        ("Embedded Software Engineering Intern", "engineering", ["hardware", "software"]),
        ("Nurse Extern", "healthcare", ["other"]),
        # Banking & advisory is retail banking and wealth, not IB: the title decides.
        ("Wealth Management, Intern", "banking_advisory", ["asset_wealth_mgmt"]),
        ("Retail Banking, Intern", "banking_advisory", ["other"]),
    ],
)  # fmt: skip
def test_broad_categories_leave_it_to_the_title(title, category, expected):
    assert coawp.classify(title, category) == expected


@pytest.mark.parametrize(
    "title,category,lead",
    [
        # jobright's business lists, through the shared classifier: a title
        # rule if one fires, else the list's field.
        ("Accounting Intern", "Accounting & Finance", "accounting_audit_tax"),
        ("Analyst, Ventures - 2027 Co-op/Intern - Toronto", "Accounting & Finance",
         "accounting_audit_tax"),
        ("Risk Consulting Intern", "Consulting", "risk_analytics"),
        ("Strategy Consulting Intern", "Consulting", "consulting_strategy"),
        ("Event Intern", "Marketing", "marketing_brand"),
        ("Social Media & NIL Creator Relations Intern", "Marketing", "marketing_brand"),
        ("Summer Sales Internship", "Sales", "sales_bizdev"),
        ("HR Intern - Talent", "Human Resources", "human_resources"),
        ("CUBS Interns", "Human Resources", "human_resources"),
        ("Administrative Intern (As-Needed)", "Management", "other"),
        ("Law School Internship Program", "Legal", "other"),
        ("Compliance Internship", "Legal", "risk_analytics"),
    ],
)  # fmt: skip
def test_jobright_business_lists(title, category, lead):
    assert roles.classify(title, category)[0] == lead
