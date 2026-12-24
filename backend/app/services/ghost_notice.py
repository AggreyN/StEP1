"""The ghost notice: when the nightly rule closes an application, say so.

The one event that earns an email of its own. An application nobody answered
is an open question its owner keeps carrying; this closes it for them. One
email per person per run, however many closed, and only to people who turned
email on (profiles.weekly_digest_opt_in covers both emails, and so does the
unsubscribe link in each).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime

from sqlalchemy.orm import Session

from app import config
from app.models import Profile, User
from app.services import digest_email, ses_email, timeline

log = logging.getLogger(__name__)


def ghost_and_notify(db: Session, now: datetime | None = None) -> int:
    """Run the ghosting rule, then tell the people it closed something for.
    Returns how many applications were ghosted, as the job ledger records.

    The events are committed before any mail goes out, so an email can be
    lost but never sent twice, and never sent about something undone.
    """
    closed = timeline.close_silent_applications(db, now)
    by_user: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for a in closed:
        by_user[a.user_id].append((a.posting.title, a.posting.company_name or "Unknown company"))
    if not config.SES_SENDER:
        return len(closed)
    for user_id, applications in by_user.items():
        try:
            _notify(db, user_id, applications)
        except Exception:  # noqa: BLE001 - one bad address must not stop the rest
            db.rollback()
            log.exception("ghost notice failed", extra={"user_id": user_id})
    return len(closed)


def _notify(db: Session, user_id: int, applications: list[tuple[str, str]]) -> bool:
    user = db.get(User, user_id)
    profile = db.get(Profile, user_id)
    if user is None or profile is None or not profile.weekly_digest_opt_in:
        return False
    unsubscribe_url = digest_email.unsubscribe_url(ses_email.unsubscribe_token(user_id))
    return ses_email.send(
        to=user.email,
        subject=digest_email.ghost_subject(applications, config.GHOST_AFTER_DAYS),
        html=digest_email.build_ghost_html(
            display_name=user.display_name,
            applications=applications,
            days=config.GHOST_AFTER_DAYS,
            site_url=config.SITE_URL,
            unsubscribe_url=unsubscribe_url,
        ),
        text=digest_email.build_ghost_text(
            display_name=user.display_name,
            applications=applications,
            days=config.GHOST_AFTER_DAYS,
            site_url=config.SITE_URL,
            unsubscribe_url=unsubscribe_url,
        ),
    )
