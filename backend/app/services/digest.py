"""The weekly digest: who is due one, what goes in it, and the background
task that sends it.

Same shape as services/ingest_scheduler.py, for the same reasons: a
background task started from the FastAPI lifespan checks the ledger — here,
profiles.weekly_digest_sent_at — rather than a timer, so a task that was
down for a day does not skip anyone's week, and a restart costs nothing.
One difference from ingest: a failure sending to one person must not stop
the others, so each send gets its own try/except and its own commit, not a
single all-or-nothing batch.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import config
from app.database import SessionLocal
from app.models import Application, MatchScore, Posting, Profile, SavedPosting, User
from app.services import digest_email, ses_email
from app.services.quotes import quote_of_the_week

log = logging.getLogger(__name__)

_MIN_CHECK_SECONDS = 2.0
_in_flight = threading.Event()

# Same idea as matching.py's _LOCK_NAMESPACE (5171): a distinct integer so
# this feature's advisory lock can't collide with another's.
_LOCK_NAMESPACE = 5172


def interval() -> timedelta:
    return timedelta(hours=config.DIGEST_INTERVAL_HOURS)


def due_profiles(db: Session, now: datetime | None = None) -> list[int]:
    """user_ids opted in, with no digest sent inside the interval."""
    now = now or datetime.now(UTC)
    cutoff = now - interval()
    rows = db.execute(
        select(Profile.user_id).where(
            Profile.weekly_digest_opt_in.is_(True),
            Profile.onboarded_at.is_not(None),
            (Profile.weekly_digest_sent_at.is_(None)) | (Profile.weekly_digest_sent_at < cutoff),
        )
    )
    return [r[0] for r in rows]


def _weekly_counts(db: Session, user_id: int, since: datetime) -> tuple[int, int]:
    applied = (
        db.execute(
            select(Application.id).where(
                Application.user_id == user_id, Application.applied_at >= since
            )
        )
        .fetchall()
    )
    saved = (
        db.execute(
            select(SavedPosting.user_id).where(
                SavedPosting.user_id == user_id, SavedPosting.created_at >= since
            )
        )
        .fetchall()
    )
    return len(applied), len(saved)


def _suggestions(db: Session, user_id: int, limit: int) -> list[tuple[str, str, str, str]]:
    """Up to `limit` unapplied, unsaved postings, best match first."""
    applied_ids = select(Application.posting_id).where(Application.user_id == user_id)
    saved_ids = select(SavedPosting.posting_id).where(SavedPosting.user_id == user_id)
    rows = db.execute(
        select(Posting)
        .join(MatchScore, MatchScore.posting_id == Posting.id)
        .where(
            MatchScore.user_id == user_id,
            Posting.active.is_(True),
            Posting.is_visible.is_(True),
            Posting.id.not_in(applied_ids),
            Posting.id.not_in(saved_ids),
        )
        .order_by(MatchScore.score.desc())
        .limit(limit)
    ).scalars()
    return [
        (p.title, p.company_name or "Unknown company", ", ".join(p.locations[:1]), p.url)
        for p in rows
    ]


def send_one(db: Session, user_id: int, *, now: datetime) -> bool:
    """Build and send one person's digest, and mark it sent. True if SES
    took it; the ledger moves forward either way, so a dead address does not
    get retried every check forever (see docstring on the loop)."""
    user = db.get(User, user_id)
    profile = db.get(Profile, user_id)
    if user is None or profile is None:
        return False

    since = now - interval()
    applied, saved = _weekly_counts(db, user_id, since)
    suggestions = _suggestions(db, user_id, config.DIGEST_SUGGESTIONS)
    quote = quote_of_the_week(now.date())
    token = ses_email.unsubscribe_token(user_id)
    unsub_url = digest_email.unsubscribe_url(token)

    sent = ses_email.send(
        to=user.email,
        subject=digest_email.subject(applied, saved),
        html=digest_email.build_html(
            display_name=user.display_name,
            applied=applied,
            saved=saved,
            suggestions=suggestions,
            quote=quote,
            site_url=config.SITE_URL,
            unsubscribe_url=unsub_url,
        ),
        text=digest_email.build_text(
            display_name=user.display_name,
            applied=applied,
            saved=saved,
            suggestions=suggestions,
            quote=quote,
            site_url=config.SITE_URL,
            unsubscribe_url=unsub_url,
        ),
    )
    profile.weekly_digest_sent_at = now
    db.commit()
    return sent


def send_due(now: datetime | None = None) -> int:
    """Send every due digest. Blocking; call off the event loop. Returns how
    many were due (sent or not — see send_one)."""
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(:ns)"), {"ns": _LOCK_NAMESPACE})
        user_ids = due_profiles(db, now)
        for user_id in user_ids:
            try:
                send_one(db, user_id, now=now)
            except Exception:  # noqa: BLE001 - one bad address must not stop the rest
                db.rollback()
                log.exception("digest send failed", extra={"user_id": user_id})
        return len(user_ids)


# --------------------------------------------------------------------------- #
# The background task — identical shape to ingest_scheduler's.
# --------------------------------------------------------------------------- #


async def _in_a_thread_of_its_own(work) -> None:
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def finish(error: BaseException | None) -> None:
        if done.cancelled():
            return
        if error is None:
            done.set_result(None)
        else:
            done.set_exception(error)

    def run() -> None:
        try:
            work()
        except BaseException as exc:  # noqa: BLE001 — handed to whoever is waiting
            error = exc
        else:
            error = None
        try:
            loop.call_soon_threadsafe(finish, error)
        except RuntimeError:
            pass

    threading.Thread(target=run, name="digest", daemon=True).start()
    await done


async def _loop() -> None:
    pause = max(config.DIGEST_CHECK_MINUTES * 60, _MIN_CHECK_SECONDS)
    while True:
        _in_flight.set()
        try:
            await _in_a_thread_of_its_own(send_due)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("digest check failed")
        finally:
            _in_flight.clear()
        await asyncio.sleep(pause)


def start() -> asyncio.Task | None:
    """Start the task if SES_SENDER is set. Call from a running event loop."""
    if not config.SES_SENDER:
        log.info("weekly digest is off (SES_SENDER is empty)")
        return None
    log.info(
        "weekly digest is on",
        extra={
            "interval_hours": config.DIGEST_INTERVAL_HOURS,
            "check_minutes": config.DIGEST_CHECK_MINUTES,
        },
    )
    return asyncio.create_task(_loop(), name="digest-scheduler")


def _wait_until_idle(seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _in_flight.is_set():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


async def stop(task: asyncio.Task | None) -> None:
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    if _in_flight.is_set():
        await asyncio.to_thread(_wait_until_idle, config.INGEST_SHUTDOWN_GRACE_S)
