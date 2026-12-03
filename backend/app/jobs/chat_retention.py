"""Nightly chat retention, runnable by hand or from a scheduler:

    python -m app.jobs.chat_retention

Deletes every assistant conversation untouched for CHAT_RETENTION_DAYS, with
its messages. The privacy policy promises this, so something must run it
every day: like app.jobs.ghost, it runs only when scheduled.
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
