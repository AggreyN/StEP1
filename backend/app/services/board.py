"""The shared board in a few numbers: nothing about any user, nothing that
differs by who is asking. GET /stats serves it publicly; the assistant's
get_board_stats reads the same, so the two can never disagree."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Posting
from app.schemas import StatsOut
from app.services import dedupe, ingest_scheduler
from app.sources import backfill
from app.sources.roles import ROLE_LABELS


def stats(db: Session) -> StatsOut:
    open_now = (Posting.active.is_(True), Posting.is_visible.is_(True), dedupe.SHOWN)
    postings, companies = db.execute(
        select(func.count(), func.count(func.distinct(Posting.company_id))).where(*open_now)
    ).one()
    states = ingest_scheduler.source_states(db, list(backfill.SOURCES))
    return StatsOut(
        active_postings=postings,
        companies=companies,
        # Counted from the classifier, "other" included: it is a family a
        # posting can be in, and the number should not change when one is.
        role_families=len(ROLE_LABELS),
        updated_at=ingest_scheduler.board_updated_at(states),
    )
