"""Chat retention, by hand:

    python -m app.jobs.chat_retention

Deletes every assistant conversation untouched for CHAT_RETENTION_DAYS, with
its messages. The privacy policy promises this.

In production the API runs it itself, nightly, from the same background loop
as the listings refresh (services/ingest_scheduler.JOBS). This entry point is
for running it now, or for a deployment with AUTO_INGEST=false.
"""

from __future__ import annotations

import logging

from app.database import SessionLocal
from app.logging_config import setup as setup_logging
from app.services.chat import drop_stale

log = logging.getLogger("jobs.chat_retention")


def main() -> int:
    setup_logging()
    with SessionLocal() as db:
        count = drop_stale(db)
    log.info("chat retention finished", extra={"deleted": count})
    return count


if __name__ == "__main__":
    main()
