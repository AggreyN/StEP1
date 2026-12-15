"""Sifter: finance internships and first jobs, with class years and deadlines.

    https://sifter.finance/jobs.json

Off unless SIFTER_ENABLED. Sifter's GitHub repo has no licence and its site
terms say nothing about reusing the board. What it does publish is an MCP
server, and that server reads this one public file and nothing else; this
reads the same file, without running their code or needing Node. Whether
that is permission enough is the owner's call, which is why it is off.

What it adds that no other list does: the graduating classes a role is for
("Class of 2029"), and an apply-by date where the firm gives one. Links go
straight to the employer.

Its `area` leads classification, the same way coawp's category does
(sources/coawp.py): "Summer Analyst" alone names no field.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from app import config
from app.sources import roles as r
from app.sources.base import NormalizedPosting, Source, clean_list, is_remote, url_key
from app.sources.github_list import fetch_bytes

log = logging.getLogger(__name__)

AREA_ROLES: dict[str, str] = {
    "investment_banking": r.IB_MNA,
    "sales_trading": r.QUANT,
    "asset_management": r.ASSET_WEALTH,
    "wealth_management": r.ASSET_WEALTH,
    "equity_research": r.EQUITY_RESEARCH,
    "quant": r.QUANT,
    "credit": r.CORP_FINANCE,
    "corporate_finance": r.CORP_FINANCE,
    "accounting": r.ACCOUNTING,
    "consulting": r.CONSULTING,
    "risk_compliance": r.RISK,
    "client_service": r.SALES,
    "operations": r.OPERATIONS,
}


def _date(value) -> date | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _pay(pay) -> tuple[Decimal | None, Decimal | None, str | None]:
    # Only the units the rest of the app shows. A weekly or monthly figure is
    # left out rather than converted on a guess about hours.
    if not isinstance(pay, dict) or pay.get("per") not in ("hour", "year"):
        return None, None, None
    try:
        low = Decimal(str(pay["min"])) if pay.get("min") is not None else None
        high = Decimal(str(pay["max"])) if pay.get("max") is not None else low
    except (InvalidOperation, ValueError):
        return None, None, None
    return low, high, pay["per"]


def normalize(row: dict, today: date | None = None) -> NormalizedPosting | None:
    title = (row.get("role") or "").strip()
    company = (row.get("firm") or "").strip()
    url = (row.get("apply_url") or "").strip()
    if not (title and company and url.startswith(("http://", "https://"))):
        return None
    page = (row.get("page") or "").rstrip("/")
    source_id = page.rsplit("/", 1)[-1] if "/jobs/role/" in page else (url_key(url) or url)[:128]
    area = (row.get("area") or "").strip() or None
    lead = AREA_ROLES.get(area or "")
    found = [role for role in r.classify(title) if role not in (lead, r.OTHER)]
    roles = [lead, *found][:3] if lead else (found or [r.OTHER])
    deadline = _date(row.get("deadline"))
    today = today or datetime.now(UTC).date()
    opened = _date(row.get("opened_on"))
    posted = datetime(opened.year, opened.month, opened.day, tzinfo=UTC) if opened else None
    locations = [loc for loc in clean_list([row.get("location")]) if loc.lower() != "multiple"]
    summer = str(row.get("summer") or "").strip()
    years = [y for y in row.get("class_years") or [] if isinstance(y, int)]
    low, high, unit = _pay(row.get("pay"))
    return NormalizedPosting(
        source=SifterSource.name,
        source_id=source_id,
        company_name=company,
        company_url=None,
        title=title,
        category=area,
        roles=roles,
        locations=locations,
        is_remote=is_remote(locations),
        terms=[f"Summer {summer}"] if summer.isdigit() else [],
        degrees=[],
        url=url,
        date_posted=posted,
        date_updated=posted,
        # The board is rebuilt daily; a role whose deadline passed since is closed.
        active=deadline is None or deadline >= today,
        is_visible=True,
        salary_min=low,
        salary_max=high,
        salary_unit=unit,
        kind="new_grad" if row.get("kind") == "full_time" else "internship",
        raw=row,
        class_of=sorted(set(years)),
        apply_deadline=deadline,
    )


def parse(data, today: date | None = None) -> list[NormalizedPosting]:
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        raise ValueError("sifter jobs.json has no list of jobs")
    out = []
    for row in jobs:
        if isinstance(row, dict) and (p := normalize(row, today)) is not None:
            out.append(p)
    return out


class SifterSource(Source):
    name = "sifter"
    verticals = (r.BUSINESS,)

    def fetch(self) -> Iterable[NormalizedPosting]:
        log.info("fetching listings", extra={"url": config.SIFTER_URL})
        yield from parse(json.loads(fetch_bytes(config.SIFTER_URL)))
