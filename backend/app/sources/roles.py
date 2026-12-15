"""Canonical role taxonomy + title classification.

Why this exists: the source lists' own `category` field is both too coarse and
too unstable to drive matching. Simplify ships five values (AI/ML/Data,
Software, Hardware, Product, Quant) under two different spellings, and
vanshb03 ships none at all. Meanwhile the roles a student actually wants to
filter on -- solutions architect, TPM, security, IT, cloud/infra, UX -- are
all flattened into "Software" or dropped.

So: classify off the TITLE, which every source has, and keep the source's
category only as a fallback.

Rules are ordered. First match wins, and a title may match in more than one
family (a "Security Software Engineer Intern" is both SECURITY and SOFTWARE),
so `classify()` returns a list, most specific first. Specific families are
listed before general ones for exactly that reason.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------- #
# Canonical roles
# --------------------------------------------------------------------------- #
QUANT = "quant"
AI_ML_DATA = "ai_ml_data"
DATA_ANALYTICS = "data_analytics"
SECURITY = "security"
INFRA_DEVOPS = "infra_devops"
SOLUTIONS = "solutions_architecture"
PRODUCT = "product_management"
PROGRAM = "program_management"
DESIGN_UX = "design_ux"
IT_SUPPORT = "it_support"
TECH_CONSULTING = "tech_consulting"
HARDWARE = "hardware"
RESEARCH = "research"
SOFTWARE = "software"
OTHER = "other"

# Business families. Added for the business vertical; the tech families above
# and their rules are unchanged.
IB_MNA = "ib_mna"
PRIVATE_CAPITAL = "private_capital"
EQUITY_RESEARCH = "equity_research"
ASSET_WEALTH = "asset_wealth_mgmt"
ACTUARIAL = "actuarial_insurance"
REAL_ESTATE = "real_estate"
ACCOUNTING = "accounting_audit_tax"
CORP_FINANCE = "corporate_finance_fpa"
RISK = "risk_analytics"
BUSINESS_SYSTEMS = "business_systems"
OPERATIONS = "supply_chain_ops"
HR = "human_resources"
MARKETING = "marketing_brand"
SALES = "sales_bizdev"
CONSULTING = "consulting_strategy"

ROLE_LABELS = {
    SOFTWARE: "Software Engineering",
    AI_ML_DATA: "AI / ML / Data Science",
    DATA_ANALYTICS: "Data & Business Analytics",
    HARDWARE: "Hardware & Embedded",
    QUANT: "Quantitative Finance",
    PRODUCT: "Product Management",
    PROGRAM: "Technical Program Management",
    SOLUTIONS: "Solutions & Sales Engineering",
    SECURITY: "Security",
    INFRA_DEVOPS: "Cloud, Infra & DevOps",
    DESIGN_UX: "Design & UX",
    IT_SUPPORT: "IT & Systems",
    TECH_CONSULTING: "Technology Consulting",
    RESEARCH: "Research",
    IB_MNA: "Investment Banking & M&A",
    PRIVATE_CAPITAL: "Private Equity & Venture",
    EQUITY_RESEARCH: "Equity Research",
    ASSET_WEALTH: "Asset & Wealth Management",
    ACTUARIAL: "Actuarial & Insurance",
    REAL_ESTATE: "Real Estate",
    ACCOUNTING: "Accounting, Audit & Tax",
    CORP_FINANCE: "Corporate Finance & FP&A",
    RISK: "Risk & Compliance",
    BUSINESS_SYSTEMS: "Business Systems",
    OPERATIONS: "Operations & Supply Chain",
    HR: "Human Resources",
    MARKETING: "Marketing & Communications",
    SALES: "Sales & Business Development",
    CONSULTING: "Consulting & Strategy",
    OTHER: "Other",
}

TECH, BUSINESS = "tech", "business"
VERTICALS = (TECH, BUSINESS)

# Which feeds a family belongs to. A posting's verticals are the union over
# its roles (sources/verticals.py), so a family in both puts its postings in
# both feeds: a data analyst at a bank is a tech role and a business role.
# OTHER belongs to neither; an unclassified posting gets its verticals from
# the list it came from, or its employer.
ROLE_VERTICALS: dict[str, tuple[str, ...]] = {
    SOFTWARE: (TECH,),
    AI_ML_DATA: (TECH,),
    DATA_ANALYTICS: (TECH, BUSINESS),
    HARDWARE: (TECH,),
    QUANT: (TECH, BUSINESS),
    PRODUCT: (TECH, BUSINESS),
    PROGRAM: (TECH,),
    SOLUTIONS: (TECH,),
    SECURITY: (TECH,),
    INFRA_DEVOPS: (TECH,),
    DESIGN_UX: (TECH,),
    IT_SUPPORT: (TECH,),
    TECH_CONSULTING: (TECH,),
    RESEARCH: (TECH,),
    IB_MNA: (BUSINESS,),
    PRIVATE_CAPITAL: (BUSINESS,),
    EQUITY_RESEARCH: (BUSINESS,),
    ASSET_WEALTH: (BUSINESS,),
    ACTUARIAL: (TECH, BUSINESS),
    REAL_ESTATE: (BUSINESS,),
    ACCOUNTING: (BUSINESS,),
    CORP_FINANCE: (BUSINESS,),
    RISK: (TECH, BUSINESS),
    BUSINESS_SYSTEMS: (TECH, BUSINESS),
    OPERATIONS: (BUSINESS,),
    HR: (BUSINESS,),
    MARKETING: (BUSINESS,),
    SALES: (BUSINESS,),
    CONSULTING: (BUSINESS,),
    OTHER: (),
}

# --------------------------------------------------------------------------- #
# Ordered rules: (role, compiled pattern)
#
# Ordering is the whole design. Narrow families first so that e.g. "Quant
# Developer" lands in QUANT rather than SOFTWARE, and "ML Infrastructure
# Engineer" picks up AI_ML_DATA before INFRA_DEVOPS.
# --------------------------------------------------------------------------- #
_RULES: list[tuple[str, str]] = [
    (QUANT, r"\bquant(itative)?\b|\btrading\b|\btrader\b|\bmarket\s*mak|"
            r"\bportfolio\s+(research|manage)|\bsystematic\s+(trading|strateg)|"
            r"\binvestment\s+analy|\bfundamental\s+research\b"),

    (AI_ML_DATA, r"\bml\b|\bmachine\s+learning\b|\bdeep\s+learning\b|\bai\b|"
                 r"\bartificial\s+intelligence\b|\bdata\s+scien|\bdata\s+engineer|"
                 r"\bnlp\b|\bcomputer\s+vision\b|\bllm\b|\bgen(erative)?\s*ai\b|"
                 r"\brecommend|\bapplied\s+scien|\bresearch\s+scien|"
                 r"\binference\b|\bsupercomput|\bhpc\b|\bhigh\s+performance\s+comput"),

    (SECURITY, r"\bsecurity\b|\bcyber|\binfosec\b|\bappsec\b|\bpen(etration)?\s*test|"
               r"\bthreat\b|\bvulnerab|\bcryptograph|\bgrc\b|\btrust\s*(and|&)\s*safety\b"),

    (INFRA_DEVOPS, r"\bdevops\b|\bsre\b|\bsite\s+reliability\b|\bplatform\s+engineer|"
                   r"\binfrastructure\b|\bcloud\b|\bkubernetes\b|\bnetwork\s+engineer|"
                   r"\bobservability\b|\bdeveloper\s+(experience|productivity)\b"),

    (SOLUTIONS, r"\bsolutions?\s+(architect|engineer|consult|special)|"
                r"\bsales\s+engineer|\bpre[\s-]?sales\b|\bcustomer\s+engineer|"
                r"\bforward\s+deployed\b|\bimplementation\s+(engineer|consult)|"
                r"\btechnical\s+account\s+manage|\bfield\s+engineer|"
                r"\bpartner\s+engineer|\bdeveloper\s+(advocate|relations)\b"),

    (PROGRAM, r"\btechnical\s+program\s+manage|\btpm\b|\bprogram\s+manage|"
              r"\bproject\s+manage|\bscrum\b|\bagile\s+coach|\bchief\s+of\s+staff\b"),

    (PRODUCT, r"\bproduct\s+manage|\bproduct\s+manager\b|\bapm\b|\bpm\s+intern\b|"
              r"\bproduct\s+owner\b|\bproduct\s+strateg|\bproduct\s+analy|"
              r"\bproduct\s+operations\b|\bgrowth\s+product\b|\btechnical\s+product\b"),

    (DESIGN_UX, r"\bux\b|\bui\s*/?\s*ux\b|\buser\s+experience\b|\buser\s+research\b|"
                r"\bproduct\s+design|\binteraction\s+design|\bvisual\s+design|"
                r"\bdesign\s+research"),

    (TECH_CONSULTING, r"\btechnology\s+consult|\btech(nical)?\s+consult|"
                      r"\bbusiness\s+technology\b|\bdigital\s+(transformation|strateg)|"
                      r"\bmanagement\s+consult|\btechnology\s+(analyst|advisory)\b"),

    (IT_SUPPORT, r"\bit\s+(intern|support|operations|services|analyst|audit)|"
                 r"\binformation\s+technology\b|\bsystems?\s+admin|\bhelp\s*desk\b|"
                 r"\bend\s+user\s+comput|\bservice\s+desk\b|\berp\b|\bsalesforce\b|"
                 r"\bsap\b|\bworkday\b|\bidentity\s+(and|&)\s+access\b"),

    (DATA_ANALYTICS, r"\bdata\s+analy|\bbusiness\s+intelligence\b|\bbi\s+(analyst|develop)|"
                     r"\banalytics\b|\bbusiness\s+analy|\breporting\s+analy|"
                     r"\bdata\s+(governance|quality|management)\b|\btableau\b|\bpower\s*bi\b|"
                     r"\binsights?\s+analy|\bdecision\s+scien"),

    (HARDWARE, r"\bhardware\b|\bfirmware\b|\bembedded\b|\basic\b|\bfpga\b|\bvlsi\b|"
               r"\bsilicon\b|\banalog\b|\bmixed[\s-]?signal\b|\brf\b|\bpcb\b|"
               r"\belectrical\s+engineer|\bmechanical\s+engineer|\brobotic|"
               r"\bsignal\s+(integrity|process)|\bthermal\b|\bcircuit\b|"
               r"\bdesign\s+verification\b|\bphysical\s+design\b"),

    (RESEARCH, r"\bresearch\s+(intern|assistant|engineer)\b|\bphd\s+(intern|research)\b|"
               r"\br\s*&\s*d\b|\bresearch\s+(and|&)\s+development\b"),

    (SOFTWARE, r"\bsoftware\b|\bswe\b|\bfull[\s-]?stack\b|\bfront[\s-]?end\b|"
               r"\bback[\s-]?end\b|\bmobile\b|\bios\b|\bandroid\b|\bweb\s+develop|"
               r"\bapplication\s+develop|\bgame\s+develop|\bqa\b|\bquality\s+assurance\b|"
               r"\bautomation\s+engineer|\bcompiler\b|\bdistributed\s+systems\b|"
               r"\bmember\s+of\s+technical\s+staff\b|\bmts\b|"
               r"\bdeveloper\b|\bprogrammer\b|\bengineer(ing)?\b"),
]

# --------------------------------------------------------------------------- #
# Business families: a second pass, kept apart from _RULES on purpose.
#
# _RULES is validated against thousands of real tech postings, so the business
# rules never change what it says. A title keeps every role _RULES gives it,
# in the same order; business roles fill the slots left over. Only a title no
# tech rule recognises can lead with a business role ("Accounting Intern").
#
# Narrowest first: "Investment Banking Strategy" is IB before it is
# consulting, "Private Equity Analyst" private capital before anything else.
# Patterns are tighter than they could be, because titles carry team names:
# "Machine Learning Engineer, Supply Chain" is an ML role, and "Quality
# Assurance" is testing, not audit.
# --------------------------------------------------------------------------- #
_BUSINESS_RULES: list[tuple[str, str]] = [
    (
        IB_MNA,
        r"\binvestment\s+bank|\bibd\b|\bm\s*&\s*a\b|\bmergers\b|\bcapital\s+markets\b|"
        r"\bleveraged\s+finance\b|\bdcm\b|\becm\b|\brestructuring\b",
    ),
    (
        PRIVATE_CAPITAL,
        r"\bprivate\s+equity\b|\bventure\s+capital\b|\bprivate\s+credit\b|"
        r"\bgrowth\s+equity\b|\bprivate\s+markets\b",
    ),
    (EQUITY_RESEARCH, r"\bequity\s+research\b|\binvestment\s+research\b|\bcredit\s+research\b"),
    (
        ASSET_WEALTH,
        r"\basset\s+(and\s+wealth\s+)?management\b|\bwealth\s+management\b|"
        r"\bportfolio\s+manag|\bprivate\s+bank|\bfinancial\s+advis|"
        r"\binvestment\s+management\b",
    ),
    (ACTUARIAL, r"\bactuar|\binsurance\b|\bclaims\s+analy|\bunderwrit"),
    (REAL_ESTATE, r"\breal\s+estate\b|\breit\b|\bcre\b|\bproperty\s+management\b"),
    (
        ACCOUNTING,
        r"\baudit|\btax\b|\baccounting\b|\baccountant\b|(?<!quality\s)\bassurance\b|"
        r"\bfinancial\s+reporting\b|\bcpa\b",
    ),
    (
        CORP_FINANCE,
        r"\bfp\s*&\s*a\b|\bcorporate\s+finance\b|\btreasury\b|"
        r"\bfinancial\s+analy|\bfinancial\s+planning\b|\bcontroller'?s?\s+(intern|analyst|group)|"
        r"\bfinance\s+(intern|analyst|associate|rotation|co-?op)",
    ),
    (RISK, r"\brisk\b|\bcompliance\b|\bkyc\b|\bfinancial\s+crime|\bfraud\b"),
    (
        BUSINESS_SYSTEMS,
        r"\bbusiness\s+systems?\b|\bsystems\s+analyst\b|\berp\b|\bsap\b|"
        r"\bworkday\s+(analyst|consult)|\bnetsuite\b|\boracle\s+(financials|cloud)\b",
    ),
    (
        OPERATIONS,
        r"\bsupply\s+chain\b|\blogistics\b|\bprocurement\b|\bsourcing\b|"
        r"\binventory\b|\bpurchasing\b|\bbusiness\s+operations\b|\boperations\s+analy",
    ),
    (
        HR,
        r"\bhuman\s+resources\b|\bhr\b|\btalent\s+acquisition\b|\brecruit(ing|er)\b|"
        r"\bcompensation\b|\bpeople\s+(operations|analytics|team)\b",
    ),
    (
        MARKETING,
        r"\bmarketing\b|\bbrand\s+(marketing|management|manager|strategy)\b|"
        r"\b(corporate|internal|external|marketing|strategic)\s+communications\b|"
        r"\bpublic\s+relations\b|\bsocial\s+media\b|\bmerchandis",
    ),
    (
        SALES,
        r"\bsales\b|\bbusiness\s+development\b|\baccount\s+(executive|manage)|\bgtm\b|"
        r"\bgo[\s-]to[\s-]market\b|\bcustomer\s+success\b|\bpartnerships\b",
    ),
    (
        CONSULTING,
        r"\bconsult|\b(corporate|business|growth)\s+strategy\b|"
        r"\bstrategy\s+(intern|analyst|associate|consult|and\s+operations|&\s+operations)|"
        r"\bcorporate\s+development\b|\badvisory\b|\bstrategic\s+(planning|initiatives)\b",
    ),
]

_COMPILED = [(role, re.compile(pat, re.I)) for role, pat in _RULES]
_BUSINESS_COMPILED = [(role, re.compile(pat, re.I)) for role, pat in _BUSINESS_RULES]

# A narrow family that means a general one does not apply. "Equity Research
# Intern" matches the RESEARCH rule's "research intern", but it is not R&D,
# and leaving RESEARCH on it would put it in the tech feed.
_DISPLACES = {EQUITY_RESEARCH: RESEARCH}

# Source `category` values, both spellings, as the fallback when no title rule
# fires. Deliberately coarse -- this is the safety net, not the mechanism.
_CATEGORY_FALLBACK = {
    "software": SOFTWARE,
    "software engineering": SOFTWARE,
    "ai/ml/data": AI_ML_DATA,
    "data science, ai & machine learning": AI_ML_DATA,
    "hardware": HARDWARE,
    "hardware engineering": HARDWARE,
    "product": PRODUCT,
    "product management": PRODUCT,
    "quant": QUANT,
    "quantitative finance": QUANT,
    # The jobright.ai lists, one per field; the list says which.
    "data analysis": DATA_ANALYTICS,
    "business analyst": DATA_ANALYTICS,
    # jobright.ai's business lists. "Management" and "Legal" name no family:
    # a title neither recognises stays OTHER, in the business feed by its list.
    "accounting & finance": ACCOUNTING,
    "consulting": CONSULTING,
    "marketing": MARKETING,
    "sales": SALES,
    "human resources": HR,
}


def _hits(title: str, compiled: list[tuple[str, re.Pattern]]) -> list[str]:
    return [role for role, pat in compiled if pat.search(title)]


def classify(title: str, category: str | None = None) -> list[str]:
    """Return canonical roles for a posting, most specific first, at most 3.

    Tech rules first, unchanged; business roles fill what is left. Always
    returns at least one element; falls back to the source category, then to
    OTHER.
    """
    tech = _hits(title, _COMPILED)
    business = _hits(title, _BUSINESS_COMPILED)
    for narrow, general in _DISPLACES.items():
        if narrow in business and general in tech:
            tech.remove(general)
    fallback = _CATEGORY_FALLBACK.get(category.strip().lower()) if category else None
    if tech:
        roles = tech[:3] + business
    elif business:
        # The list's own category still counts: a Simplify "Quant" posting
        # titled "Model Risk Intern" is risk first, and quant still.
        roles = business + ([fallback] if fallback else [])
    else:
        roles = [fallback or OTHER]
    out: list[str] = []
    for role in roles:
        if role not in out:
            out.append(role)
    return out[:3]
