"""Automatic refresh: keep the listings no more than a day old.

A background task, started from the FastAPI lifespan, looks at the clock at
startup and then every INGEST_CHECK_MINUTES. For each source whose last
*successful* ingest is older than INGEST_INTERVAL_HOURS (or that has never had
one) it runs the same code as `python -m app.sources.backfill`.

Three properties follow from deciding off the ledger rather than off a timer:

  * A laptop that was closed overnight catches up when the API next starts,
    because the first check happens at startup.
  * A failed run does not count, so it is retried at the next check —
    minutes later, not a day later.
  * Restarts are free. `--reload` can restart the process fifty times in an
    afternoon and the ledger still says the last success was at 9 a.m.

The ingest runs in a worker thread so requests keep being served, and under a
Postgres advisory lock so two processes (several workers, or a restart
overlapping the process it replaces) never ingest at once. A process that
finds the lock taken skips this round and looks again at the next check.

When the process is told to stop, a refresh in progress is told too. It stops
at its next safe point, keeps nothing it had written, records itself as
interrupted and releases the lock, and the process waits for that for up to
INGEST_SHUTDOWN_GRACE_S. If it has not finished by then the process exits
anyway: the thread is a daemon, the database rolls the transaction back when
the connection drops, and the next ingest anywhere marks the run interrupted.

The nightly jobs (JOBS below: ghosting, and anything else that must happen
once a day) hang off the same loop and get the same properties from it. Each
is due when job_runs has no successful run of it inside its interval, so a
container that was down catches up rather than skipping a day; they run under
their own advisory lock, so two processes never run them at once and a long
ingest never holds them up; a job that fails is recorded and retried at the
next check, without stopping the others.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import config
from app.database import SessionLocal
from app.models import IngestRun, JobRun
from app.services import company_tiers, ghost_notice
from app.sources import backfill, base
from app.sources.backfill import RunResult
from app.sources.base import Source

log = logging.getLogger(__name__)

# A check interval of zero would spin the loop; nothing needs to look at the
# clock more than every few seconds, even in a demo.
_MIN_CHECK_SECONDS = 2.0

# Set for as long as a check is running in this process.
_in_flight = threading.Event()


@dataclass
class SourceState:
    source: str
    last_success_at: datetime | None = None
    last_attempt_at: datetime | None = None
    fetched: int = 0
    upserted: int = 0
    deactivated: int = 0
    error: str | None = None
    unfinished: bool = False  # the last attempt has no finished_at


def interval() -> timedelta:
    return timedelta(hours=config.INGEST_INTERVAL_HOURS)


def source_states(db: Session, names: list[str]) -> list[SourceState]:
    """For each source: when it last succeeded, and how its last attempt went.
    Two queries however many sources or runs there are."""
    states = {name: SourceState(name) for name in names}
    if not names:
        return []

    # A success is a run that finished without an error. A run the truncated-
    # file guard flagged carries an error and so is not one: upstream looked
    # broken, and the right response is to look again soon.
    for source, finished in db.execute(
        select(IngestRun.source, func.max(IngestRun.finished_at))
        .where(
            IngestRun.source.in_(names),
            IngestRun.error.is_(None),
            IngestRun.finished_at.is_not(None),
        )
        .group_by(IngestRun.source)
    ):
        states[source].last_success_at = finished

    latest = (
        select(IngestRun)
        .where(IngestRun.source.in_(names))
        .distinct(IngestRun.source)
        .order_by(IngestRun.source, IngestRun.id.desc())
    )
    for run in db.scalars(latest):
        state = states[run.source]
        state.last_attempt_at = run.finished_at or run.started_at
        state.fetched, state.upserted, state.deactivated = (
            run.fetched,
            run.upserted,
            run.deactivated,
        )
        state.error = run.error
        state.unfinished = run.finished_at is None
    return [states[name] for name in names]


def board_updated_at(states: list[SourceState]) -> datetime | None:
    """When the board as a whole was last known to be current: the oldest of
    the sources' last successes. Every source has been refreshed at least
    this recently. None until some source has succeeded once."""
    successes = [s.last_success_at for s in states if s.last_success_at is not None]
    return min(successes) if successes else None


def due_sources(db: Session, names: list[str], now: datetime | None = None) -> list[str]:
    """Sources with no successful ingest inside the interval."""
    now = now or datetime.now(UTC)
    return [
        s.source
        for s in source_states(db, names)
        if s.last_success_at is None or now - s.last_success_at >= interval()
    ]


def run_due(
    registry: dict[str, type[Source]] | None = None, now: datetime | None = None
) -> list[RunResult] | None:
    """One check: ingest whatever is due. Blocking; call it off the event loop.

    Returns the runs it made ([] when nothing was due), or None when another
    process held the lock and this one stood down.
    """
    registry = backfill.SOURCES if registry is None else registry
    names = list(registry)
    if base.cancel.is_set():
        return []

    _in_flight.set()
    try:
        # Looked at before the lock: the common case is "nothing is due", and
        # that should cost one query, not a lock round-trip every half hour.
        with SessionLocal() as db:
            if not due_sources(db, names, now):
                return []

        with backfill.ingest_lock(wait=False) as held:
            if not held:
                log.info("ingest skipped: another process is running one")
                return None
            with SessionLocal() as db:
                backfill.close_interrupted_runs(db)
                # Looked at again under the lock: whoever held it a moment
                # ago may have just done this work.
                due = due_sources(db, names, now)
                return backfill.ingest_each(db, due, registry)
    finally:
        _in_flight.clear()


# --------------------------------------------------------------------------- #
# Nightly jobs, on the same loop
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Job:
    name: str
    every: timedelta
    # (db, now) -> how many rows it changed. Commits its own work.
    run: Callable[[Session, datetime], int]


def _chat_retention(db: Session, now: datetime) -> int:
    # Imported here: services.chat reaches this module through its tools
    # (chat_tools -> board -> ingest_scheduler), so a top-level import is a cycle.
    from app.services import chat

    return chat.drop_stale(db, now)


JOBS: dict[str, Job] = {
    job.name: job
    for job in (
        Job(
            "ghost",
            timedelta(hours=config.GHOST_INTERVAL_HOURS),
            ghost_notice.ghost_and_notify,
        ),
        # The privacy policy promises this one.
        Job(
            "chat_retention",
            timedelta(hours=config.RETENTION_INTERVAL_HOURS),
            _chat_retention,
        ),
        # Last: the only one that waits on somebody else's server.
        Job(
            "enrich_companies",
            timedelta(hours=config.ENRICH_INTERVAL_HOURS),
            company_tiers.enrich_companies,
        ),
    )
}

# Not the ingest lock: a long refresh must not hold the nightly jobs up, nor
# the other way round. Each still runs in one process at a time.
JOBS_LOCK_KEY = (5174, 1)


def due_jobs(db: Session, jobs: dict[str, Job], now: datetime | None = None) -> list[str]:
    """Jobs with no successful run inside their interval. One query."""
    now = now or datetime.now(UTC)
    last = {
        job: finished
        for job, finished in db.execute(
            select(JobRun.job, func.max(JobRun.finished_at))
            .where(
                JobRun.job.in_(list(jobs)),
                JobRun.error.is_(None),
                JobRun.finished_at.is_not(None),
            )
            .group_by(JobRun.job)
        )
    }
    return [
        name
        for name, job in jobs.items()
        if last.get(name) is None or now - last[name] >= job.every
    ]


def _run_job(db: Session, job: Job, now: datetime) -> None:
    run = JobRun(job=job.name, started_at=datetime.now(UTC))
    db.add(run)
    db.commit()
    try:
        run.affected = job.run(db, now)
        run.finished_at = datetime.now(UTC)
        db.commit()
        log.info("job finished", extra={"job": job.name, "affected": run.affected})
    except Exception as exc:  # noqa: BLE001 - one job failing must not stop the others
        db.rollback()
        run.error = f"{type(exc).__name__}: {exc}"[:500]
        run.finished_at = datetime.now(UTC)
        db.commit()
        log.exception("job failed", extra={"job": job.name})


def run_due_jobs(
    jobs: dict[str, Job] | None = None, now: datetime | None = None
) -> list[str] | None:
    """One check: run whichever nightly jobs are due. Blocking; call it off
    the event loop. Returns the names it ran ([] when none was due), or None
    when another process held the lock and this one stood down."""
    jobs = JOBS if jobs is None else jobs
    now = now or datetime.now(UTC)
    if base.cancel.is_set():
        return []

    _in_flight.set()
    try:
        # The common case is "nothing is due": one query, no lock round-trip.
        with SessionLocal() as db:
            if not due_jobs(db, jobs, now):
                return []

        with backfill.ingest_lock(wait=False, key=JOBS_LOCK_KEY) as held:
            if not held:
                log.info("jobs skipped: another process is running them")
                return None
            ran = []
            with SessionLocal() as db:
                # Under the lock nobody else is mid-run: an unfinished row is
                # a process that died. It is not a success, so the job reruns.
                db.execute(
                    update(JobRun)
                    .where(JobRun.finished_at.is_(None))
                    .values(finished_at=now, error=backfill.INTERRUPTED)
                )
                db.commit()
                # Looked at again under the lock: whoever held it a moment
                # ago may have just done this work.
                for name in due_jobs(db, jobs, now):
                    if base.cancel.is_set():
                        break
                    _run_job(db, jobs[name], now)
                    ran.append(name)
            return ran
    finally:
        _in_flight.clear()


# --------------------------------------------------------------------------- #
# The background task
# --------------------------------------------------------------------------- #


async def _in_a_thread_of_its_own(work) -> None:
    """Run blocking work off the event loop, in a daemon thread.

    Not asyncio.to_thread: its threads belong to a pool that the interpreter
    waits for on exit. A refresh stuck on something that ignores the request
    to stop would then hold the process open until it was killed. A daemon
    thread cannot: when the grace period is over, the process goes.
    """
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
            pass  # the loop has closed; nobody is waiting

    threading.Thread(target=run, name="ingest", daemon=True).start()
    await done


async def _loop() -> None:
    pause = max(config.INGEST_CHECK_MINUTES * 60, _MIN_CHECK_SECONDS)
    while True:
        # Each in its own try: a refresh that fails must not stop the nightly
        # jobs, nor the other way round.
        for check, what in ((run_due, "ingest"), (run_due_jobs, "jobs")):
            try:
                # A thread, because each is seconds of blocking network,
                # parsing and SQL; on the event loop it would stall every
                # request.
                await _in_a_thread_of_its_own(check)
            except asyncio.CancelledError:
                raise
            except Exception:
                # The database being down at 3 a.m. must not end automatic
                # refresh for the life of the process. Log it and look again.
                log.exception("%s check failed", what)
        await asyncio.sleep(pause)


def start() -> asyncio.Task | None:
    """Start the task if AUTO_INGEST is on: the listings refresh and the
    nightly jobs. Call from a running event loop."""
    base.cancel.clear()
    if not config.AUTO_INGEST:
        log.info("automatic refresh and nightly jobs are off (AUTO_INGEST=false)")
        return None
    log.info(
        "automatic refresh and nightly jobs are on",
        extra={
            "interval_hours": config.INGEST_INTERVAL_HOURS,
            "check_minutes": config.INGEST_CHECK_MINUTES,
            "jobs": sorted(JOBS),
        },
    )
    return asyncio.create_task(_loop(), name="ingest-scheduler")


def _wait_until_idle(seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _in_flight.is_set():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


async def stop(task: asyncio.Task | None) -> None:
    """Stop checking, and give a refresh in progress the chance to stop
    cleanly. Returns within INGEST_SHUTDOWN_GRACE_S whatever it is doing."""
    # Told first, so that it is already winding down while the loop is
    # being cancelled.
    base.cancel.set()
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    if _in_flight.is_set():
        log.info("waiting for the refresh in progress to stop")
        started = time.monotonic()
        stopped = await asyncio.to_thread(_wait_until_idle, config.INGEST_SHUTDOWN_GRACE_S)
        waited = round(time.monotonic() - started, 1)
        if not stopped:
            # Left set: whenever the straggler next looks, it still stops.
            log.error(
                "refresh did not stop in time; exiting with it unfinished",
                extra={"waited_s": waited},
            )
            return
        log.info("refresh stopped cleanly", extra={"waited_s": waited})
    # Honoured, so withdrawn. The process is normally about to exit, but a
    # server that is reloaded in place keeps this module, and a manual
    # backfill in the same process must not find itself already cancelled.
    base.cancel.clear()
