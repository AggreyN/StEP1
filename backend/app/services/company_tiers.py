"""How big each employer is: a nightly job, and the one rule for size bands.

Two sources, in order. A seed file of well-known employers
(app/data/known_employers.csv) settles those with no network, so the names
people ask about have a size from the first run. Everyone else is looked up
on Wikidata, ENRICH_BATCH a night, employers with an open posting first.
Seeded rows go stale like any other and a Wikidata answer then replaces them.

Writes `companies` only: never postings, never anything of a user's.
"""

from __future__ import annotations

import csv
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import config
from app.models import Company, Posting
from app.services import wikidata
from app.sources import base

log = logging.getLogger(__name__)

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "known_employers.csv"

TIERS = ((50_000, "mega"), (5_000, "large"), (500, "mid"), (0, "small"))
TIER_NAMES = tuple(name for _, name in TIERS)

# Between lookups (two requests each). Wikidata answers a faster client with
# 429s, and nothing is waiting for this job.
PAUSE_S = 1.0
# This many failures in a row is Wikidata or our network, not one odd company.
GIVE_UP_AFTER = 5


def tier_for(employees: int | None) -> str | None:
    if employees is None or employees < 0:
        return None
    return next(name for floor, name in TIERS if employees >= floor)


def _size(company: Company, employees: int) -> None:
    company.employee_count = employees
    company.tier = tier_for(employees)


def known_employers() -> dict[str, int]:
    with SEED_FILE.open(newline="", encoding="utf-8") as f:
        return {row["normalized_name"]: int(row["employees"]) for row in csv.DictReader(f)}


def seed(db: Session, now: datetime) -> int:
    """Size the well-known employers nothing has looked at yet. No network."""
    known = known_employers()
    fresh = db.scalars(
        select(Company).where(
            Company.enriched_at.is_(None), Company.normalized_name.in_(list(known))
        )
    ).all()
    for company in fresh:
        _size(company, known[company.normalized_name])
        company.enriched_at = now
    db.commit()
    return len(fresh)


def queue(db: Session, now: datetime, limit: int) -> list[Company]:
    """Who to look up next: never looked at, or not for ENRICH_REFRESH_DAYS.

    Employers with an open posting come first. The table keeps every employer
    ever listed, several times as many as are hiring now, and at ENRICH_BATCH
    a night the order decides whether the board is covered in days or months.
    """
    stale = now - timedelta(days=config.ENRICH_REFRESH_DAYS)
    hiring = (
        select(1)
        .where(
            Posting.company_id == Company.id,
            Posting.active.is_(True),
            Posting.is_visible.is_(True),
        )
        .exists()
    )
    return list(
        db.scalars(
            select(Company)
            .where(or_(Company.enriched_at.is_(None), Company.enriched_at < stale))
            .order_by(hiring.desc(), Company.enriched_at.asc().nulls_first(), Company.id)
            .limit(limit)
        )
    )


def enrich_companies(db: Session, now: datetime | None = None) -> int:
    """One night's work. Returns how many companies it settled.

    A company Wikidata does not know is settled too: enriched_at is set and
    whatever size it had is kept, so it is not asked about every night. One
    that fails is left alone and comes up again next run.

    When every lookup is failing the run stops early and raises, after keeping
    what it had: the ledger then shows an error, and the job is retried at the
    next check instead of the next night.
    """
    now = now or datetime.now(UTC)
    seeded = seed(db, now)
    agent = wikidata.user_agent()
    if agent is None:
        log.warning("WIKIDATA_CONTACT is empty: companies outside the seed file get no size")
        return seeded

    batch = queue(db, now, config.ENRICH_BATCH)
    db.commit()  # no transaction is held open while the network is slow
    settled, failures = 0, 0
    stopped: Exception | None = None
    industries: dict[str, list[Company]] = {}
    with httpx.Client(timeout=wikidata.TIMEOUT, headers={"User-Agent": agent}) as client:
        for company in batch:
            if base.cancel.is_set():
                stopped = base.Cancelled("the process is stopping")
                break
            try:
                facts = wikidata.lookup(
                    client, company.name, company.normalized_name, base.normalize_company
                )
            except (httpx.HTTPError, wikidata.WikidataError) as exc:
                failures += 1
                log.warning(
                    "company lookup failed", extra={"company_id": company.id, "error": str(exc)}
                )
                if failures >= GIVE_UP_AFTER:
                    stopped = exc
                    break
                continue
            finally:
                base.cancel.wait(PAUSE_S)
            failures = 0
            settled += 1
            company.enriched_at = now
            if facts is not None:
                company.wikidata_id = facts.qid
                _size(company, facts.employees)
                if facts.industry_qid:
                    industries.setdefault(facts.industry_qid, []).append(company)
            db.commit()

        if industries and stopped is None:
            try:
                labels = wikidata.labels_for(client, list(industries))
            except (httpx.HTTPError, wikidata.WikidataError) as exc:
                # Industry is an extra; the sizes are the point and are kept.
                log.warning("industry names not fetched", extra={"error": str(exc)})
                labels = {}
            for qid, label in labels.items():
                for company in industries.get(qid, []):
                    company.industry = label

    db.commit()
    log.info(
        "company sizes updated",
        extra={"seeded": seeded, "looked_up": len(batch), "settled": settled},
    )
    if stopped is not None:
        raise stopped
    return seeded + settled
