"""coawp: US internships across every field, one JSON file, CC BY 4.0.

    https://raw.githubusercontent.com/coawp-com/US-Internships-2027/main/listings.json

The one list here with a licence, and attribution is a link to coawp.com
(lib/site.ts SOURCES). The master file only: coawp also publishes business,
finance and tech subsets, which are the same rows again.

Classification is the other way round from every other list. Elsewhere a
title rule beats the list's own category, because the tech lists' categories
are coarse (roles.py). coawp's categories are finer than title rules can be
for business roles: "Summer Analyst" or "Associate Intern" says nothing,
while coawp's "banking_advisory" says what the job is. So here the category
leads, and the title rules add what they find after it.

Most of the list is neither tech nor business: 1,700 civil, mechanical and
other engineering roles, plus healthcare, law and teaching. Those keep only
what their titles say, and the catch-all "engineer means software" rule does
not apply to them, or every civil engineering internship would land in the
tech feed.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime

from app import config
from app.services.terms import term_ordinal
from app.sources import roles as r
from app.sources import verticals
from app.sources.base import NormalizedPosting, Source, clean_list, is_remote
from app.sources.eligibility import class_years_in
from app.sources.github_list import fetch_bytes, raw_url

log = logging.getLogger(__name__)

# coawp category -> the family it means. Categories not here (engineering,
# design, product_project, it_infrastructure, science_research, healthcare,
# legal, education, other) are too broad to name one; the title decides.
# So is banking_advisory, despite the name: it is retail banking, commercial
# lending and wealth advisory, not investment banking. It still puts a
# posting in the business feed (CATEGORY_VERTICALS).
CATEGORY_ROLES: dict[str, str] = {
    "accounting": r.ACCOUNTING,
    "capital_markets": r.IB_MNA,
    "corporate_finance": r.CORP_FINANCE,
    "investments": r.ASSET_WEALTH,
    "quantitative_finance": r.QUANT,
    "risk_compliance": r.RISK,
    "actuarial_insurance": r.ACTUARIAL,
    "consulting_strategy": r.CONSULTING,
    "marketing_communications": r.MARKETING,
    "sales_business_development": r.SALES,
    "human_resources": r.HR,
    "business_operations": r.OPERATIONS,
    "data_analytics": r.DATA_ANALYTICS,
    "ai_ml": r.AI_ML_DATA,
    "software_engineering": r.SOFTWARE,
    "cybersecurity": r.SECURITY,
}

# The feeds a category puts a posting in whatever its title says.
CATEGORY_VERTICALS: dict[str, tuple[str, ...]] = {
    **{
        c: (r.BUSINESS,)
        for c in (
            "accounting", "banking_advisory", "capital_markets", "corporate_finance",
            "investments", "quantitative_finance", "risk_compliance", "actuarial_insurance",
            "consulting_strategy", "marketing_communications", "sales_business_development",
            "human_resources", "business_operations",
        )
    },
    **{
        c: (r.TECH,)
        for c in (
            "data_analytics", "ai_ml", "software_engineering", "cybersecurity",
            "it_infrastructure",
        )
    },
}  # fmt: skip

# Categories where "engineer" in a title is not evidence of software.
_NOT_SOFTWARE = frozenset(
    {"engineering", "science_research", "healthcare", "legal", "education", "design", "other"}
)
_SAYS_SOFTWARE = re.compile(
    r"\bsoftware\b|\bswe\b|\bfull[\s-]?stack\b|\bfront[\s-]?end\b|\bback[\s-]?end\b|"
    r"\bweb\s+develop|\bmobile\b|\bios\b|\bandroid\b|\bdeveloper\b|\bprogrammer\b|\bcoding\b",
    re.I,
)


def classify(title: str, category: str | None) -> list[str]:
    """The category's family first, then what the title rules find."""
    found = r.classify(title)
    if category in _NOT_SOFTWARE and not _SAYS_SOFTWARE.search(title):
        found = [role for role in found if role != r.SOFTWARE] or [r.OTHER]
    lead = CATEGORY_ROLES.get(category or "")
    if lead is None:
        return found
    rest = [role for role in found if role not in (lead, r.OTHER)]
    return [lead, *rest][:3]


def _date(value) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def normalize(row: dict) -> NormalizedPosting | None:
    title = (row.get("title") or "").strip()
    company = (row.get("company") or "").strip()
    url = (row.get("apply_url") or "").strip()
    source_id = str(row.get("id") or "").strip()
    if not (title and company and url.startswith(("http://", "https://")) and source_id):
        return None
    category = (row.get("category") or "").strip() or None
    locations = clean_list(row.get("locations"))
    # Only terms in the one spelling the rest of the app compares.
    terms = [t for t in clean_list(row.get("terms")) if term_ordinal(t) is not None]
    posted = _date(row.get("posted"))
    return NormalizedPosting(
        source=CoawpSource.name,
        source_id=source_id,
        company_name=company,
        company_url=None,
        title=title,
        category=category,
        roles=classify(title, category),
        locations=locations,
        is_remote=row.get("work_mode") == "remote" or is_remote(locations),
        terms=terms,
        degrees=[],
        url=url,
        date_posted=posted,
        date_updated=posted,
        active=True,
        is_visible=True,
        # co-ops and student jobs are internships as far as the feed goes;
        # coawp lists no new-grad roles.
        kind="internship",
        raw=row,
        class_of=class_years_in(title),
    )


def parse(data) -> list[NormalizedPosting]:
    if not isinstance(data, list):
        raise ValueError("coawp listings.json is not a JSON array")
    out = []
    for row in data:
        if isinstance(row, dict) and (p := normalize(row)) is not None:
            out.append(p)
    return out


class CoawpSource(Source):
    name = "coawp"
    # Per posting, from coawp's own category (verticals_for).
    verticals = ()

    def verticals_for(self, category: str | None) -> tuple[str, ...]:
        return CATEGORY_VERTICALS.get(category or "", ())

    def fetch(self) -> Iterable[NormalizedPosting]:
        url = raw_url(config.COAWP_REPO, "listings.json", config.COAWP_BRANCH)
        log.info("fetching listings", extra={"repo": config.COAWP_REPO})
        yield from self.in_scope(parse(json.loads(fetch_bytes(url))))

    def in_scope(self, postings: list[NormalizedPosting]) -> list[NormalizedPosting]:
        """Only what one of the two feeds would show. A third of coawp is
        civil engineering, nursing, law and teaching; stored, it would never
        be offered to anyone, but it would swell every count and search."""
        return [
            p
            for p in postings
            if verticals.derive(
                p.roles,
                source_verticals=self.verticals_for(p.category),
                company_name=p.company_name,
            )
        ]
