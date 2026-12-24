"""Nightly ghosting rule (§6), by hand:

    python -m app.jobs.ghost

Writes a source='system' 'ghosted' event for every application that has sat
in applied|acknowledged with no status event for GHOST_AFTER_DAYS, and emails
the people who asked for email (services/ghost_notice.py).

In production the API runs this itself, nightly, from the same background
loop as the listings refresh (services/ingest_scheduler.JOBS). This entry
point is for running it now, or for a deployment with AUTO_INGEST=false.
"""

from __future__ import annotations

import logging

from app.database import SessionLocal
from app.logging_config import setup as setup_logging
from app.services.ghost_notice import ghost_and_notify

log = logging.getLogger("jobs.ghost")


def main() -> int:
    setup_logging()
    with SessionLocal() as db:
        count = ghost_and_notify(db)
    log.info("ghost job finished", extra={"ghosted": count})
    return count


if __name__ == "__main__":
    main()
