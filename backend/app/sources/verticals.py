"""Which feeds a posting belongs to: tech, business, or both.

A posting's verticals are derived, never set by hand:

    verticals = union of ROLE_VERTICALS[role] for each of its roles
              + the verticals of the list it came from
              + its employer's, when the title says nothing

A role in both verticals (data analytics, product, quant, risk) puts a
posting in both feeds, and a posting from a business list is business
whatever its title says. Multi-valued on purpose: a business intelligence
analyst at Goldman belongs in both feeds, and a single sector field would
have to drop it from one.

The employer list is the cheap fix for business titles no rule recognises
("Summer Analyst", "Associate Intern"): when the title can't be classified,
the employer can. It applies only to unclassified titles, so a software
engineer at a bank stays a tech posting.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.sources.base import normalize_company
from app.sources.roles import BUSINESS, OTHER, ROLE_VERTICALS, VERTICALS

# Banks, asset managers, insurers, the Big Four and other accounting firms,
# consultancies and exchanges, spelled as the source lists spell them.
# Matched after normalize_company, the same key `companies` is unique on.
_BUSINESS_EMPLOYER_NAMES = (
    # Banks and advisory
    "JPMorgan Chase", "JP Morgan Chase", "J.P. Morgan", "Goldman Sachs", "Morgan Stanley",
    "Bank of America", "Citi", "Citigroup", "Wells Fargo", "Barclays", "Deutsche Bank",
    "UBS", "HSBC", "BNY", "BNY Mellon", "State Street", "Northern Trust", "Capital One",
    "American Express", "TD Bank", "BMO", "Royal Bank of Canada", "RBC", "CIBC",
    "Scotiabank", "PNC", "U.S. Bank", "Truist", "Fifth Third Bank",
    "Citizens Financial Group", "Huntington Bancshares", "First Citizens BancShares",
    "Santander", "Mizuho", "Nomura", "Macquarie", "Lazard", "Evercore", "Jefferies",
    "Houlihan Lokey", "Moelis", "Centerview Partners", "Guggenheim Partners",
    "Piper Sandler", "Raymond James", "William Blair", "Stifel", "PJT Partners",
    "Perella Weinberg Partners", "Rothschild & Co",
    # Asset and wealth managers, ratings, private markets
    "BlackRock", "Vanguard", "Fidelity Investments", "PIMCO", "Wellington Management",
    "Invesco", "Capital Group", "T. Rowe Price", "Franklin Templeton", "Nuveen",
    "Charles Schwab", "Edward Jones", "LPL Financial Holdings", "Ameriprise Financial",
    "Rockefeller Capital Management", "StepStone Group", "Blackstone", "KKR",
    "The Carlyle Group", "Apollo Global Management", "Ares Management", "iCapital",
    "Morningstar", "Moody's", "S&P Global", "Fitch Ratings", "MSCI",
    # Insurers and brokers
    "Travelers", "W. R. Berkley", "Chubb", "AIG", "Allstate", "Progressive",
    "State Farm", "GEICO", "USAA", "MetLife", "Prudential Financial",
    "Northwestern Mutual", "New York Life", "MassMutual", "Guardian Life", "Pacific Life",
    "Nationwide", "Liberty Mutual", "The Hartford", "CNA Insurance", "Assurant",
    "Zurich North America", "Manulife Financial", "Principal Financial Group",
    "Auto-Owners Insurance", "American Family Insurance Group", "Marsh McLennan", "Aon",
    "Gallagher", "WTW",
    # Accounting
    "Deloitte", "PwC", "PricewaterhouseCoopers (PwC)", "EY", "Ernst & Young", "KPMG",
    "BDO USA", "Grant Thornton", "RSM", "RSM US", "Crowe", "Baker Tilly", "Moss Adams",
    "CBIZ",
    # Consulting
    "McKinsey & Company", "Boston Consulting Group", "Bain & Company", "Oliver Wyman",
    "Kearney", "Accenture", "Alvarez & Marsal", "FTI Consulting", "Guidehouse",
    "Analysis Group", "Cornerstone Research", "The Brattle Group",
    "Ankura Consulting Group", "Huron Consulting Group", "Protiviti", "ZS Associates",
    # Exchanges and agencies
    "Intercontinental Exchange", "Nasdaq", "Cboe", "CME Group", "Fannie Mae", "Freddie Mac",
)  # fmt: skip

BUSINESS_EMPLOYERS: frozenset[str] = frozenset(
    normalize_company(name) for name in _BUSINESS_EMPLOYER_NAMES
)


def employer_verticals(company_name: str | None) -> tuple[str, ...]:
    if company_name and normalize_company(company_name) in BUSINESS_EMPLOYERS:
        return (BUSINESS,)
    return ()


def derive(
    roles: Iterable[str],
    *,
    source_verticals: Iterable[str] = (),
    company_name: str | None = None,
) -> list[str]:
    """The verticals a posting belongs to, in VERTICALS order. Pure: the same
    roles, list and employer always give the same answer, which is what lets
    dedupe recompute it for any copy of a job (services/dedupe.py)."""
    roles = list(roles)
    found: set[str] = set(source_verticals)
    for role in roles:
        found.update(ROLE_VERTICALS.get(role, ()))
    if not roles or roles == [OTHER]:
        found.update(employer_verticals(company_name))
    return [v for v in VERTICALS if v in found]
