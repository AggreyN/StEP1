"""Company sizes (services/company_tiers.py), by hand:

    python -m app.jobs.enrich_companies

Sizes the well-known employers from the seed file, then looks up to
ENRICH_BATCH others on Wikidata. Without WIKIDATA_CONTACT only the first half
happens.

In production the API runs this itself, nightly, from the same background
loop as the listings refresh (services/ingest_scheduler.JOBS). This entry
point is for running it now, or for a deployment with AUTO_INGEST=false.
"""

from __future__ import annotations

import logging

from app.database import SessionLocal
from app.logging_config import setup as setup_logging
from app.services.company_tiers import enrich_companies

log = logging.getLogger("jobs.enrich_companies")


def main() -> int:
    setup_logging()
    with SessionLocal() as db:
        count = enrich_companies(db)
    log.info("company size job finished", extra={"settled": count})
    return count


if __name__ == "__main__":
    main()
