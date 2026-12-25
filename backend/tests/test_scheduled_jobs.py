"""The nightly jobs on the ingest scheduler's loop: decided off the job_runs
ledger, under their own lock, a failure recorded and retried, and the loop
runs them even when the refresh beside them fails."""

from __future__ import annotations

import asyncio
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app import config
from app.models import Application, JobRun
from app.services import ingest_scheduler
from app.services.ingest_scheduler import JOBS_LOCK_KEY, Job, run_due_jobs
from app.sources import backfill, base
from tests.conftest import make_row, onboard, register, seed


class Counting:
    """A job: counts its calls, changes three rows."""

    def __init__(self, fail: bool = False):
        self.calls = 0
        self.fail = fail

    def __call__(self, db, now) -> int:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return 3


def nightly(name: str, fn) -> Job:
    return Job(name, timedelta(hours=24), fn)


def runs(db) -> list[JobRun]:
    db.expire_all()
    return list(db.scalars(select(JobRun).order_by(JobRun.id)))


def age(db, hours: float) -> None:
    """As if every recorded run happened `hours` earlier."""
    db.execute(
        text(
            "UPDATE job_runs SET started_at = started_at - make_interval(secs => :s), "
            "finished_at = finished_at - make_interval(secs => :s)"
        ),
        {"s": hours * 3600},
    )
    db.commit()


# --------------------------------------------------------------------------- #
# Deciding
# --------------------------------------------------------------------------- #


def test_never_run_is_due_and_runs(db):
    job = Counting()
    assert run_due_jobs({"a": nightly("a", job)}) == ["a"]
    assert job.calls == 1
    (run,) = runs(db)
    assert (run.job, run.affected, run.error) == ("a", 3, None)
    assert run.finished_at is not None


def test_fresh_is_skipped_without_running(db):
    job = Counting()
    jobs = {"a": nightly("a", job)}
    run_due_jobs(jobs)
    assert run_due_jobs(jobs) == []
    assert job.calls == 1 and len(runs(db)) == 1


@pytest.mark.parametrize(("hours_ago", "due"), [(23, False), (24, True), (25, True), (72, True)])
def test_a_container_that_was_down_catches_up(db, hours_ago, due):
    job = Counting()
    jobs = {"a": nightly("a", job)}
    run_due_jobs(jobs)
    age(db, hours_ago)
    assert run_due_jobs(jobs) == (["a"] if due else [])
    assert job.calls == (2 if due else 1)


def test_a_failure_is_recorded_retried_and_stops_nothing_else(db):
    bad, good = Counting(fail=True), Counting()
    jobs = {"bad": nightly("bad", bad), "good": nightly("good", good)}
    assert run_due_jobs(jobs) == ["bad", "good"]
    by_job = {r.job: r for r in runs(db)}
    assert by_job["bad"].error == "RuntimeError: boom" and by_job["bad"].finished_at
    assert by_job["good"].error is None and by_job["good"].affected == 3

    # A failure is not a success: the next check tries it again, and only it.
    assert run_due_jobs(jobs) == ["bad"]
    assert (bad.calls, good.calls) == (2, 1)


def test_a_run_a_dead_process_left_unfinished_is_closed_and_redone(db):
    db.add(JobRun(job="a"))  # started, never finished
    db.commit()
    job = Counting()
    assert run_due_jobs({"a": nightly("a", job)}) == ["a"]
    first, second = runs(db)
    assert first.error == backfill.INTERRUPTED and first.finished_at is not None
    assert second.error is None and job.calls == 1


def test_sigterm_between_two_due_jobs_stops_before_the_second(db):
    """Shutdown during the first job lets it finish and record itself, then
    stops: the second is left for the next process, which finds it due."""
    first, second = Counting(), Counting()

    def stops_the_process(db_, now):
        base.cancel.set()  # what the SIGTERM handler does
        return first(db_, now)

    jobs = {"first": nightly("first", stops_the_process), "second": nightly("second", second)}
    try:
        assert run_due_jobs(jobs) == ["first"]
    finally:
        base.cancel.clear()
    assert (first.calls, second.calls) == (1, 0)
    (run,) = runs(db)
    assert (run.job, run.error, run.affected) == ("first", None, 3)

    # The next process picks up exactly what was left.
    assert run_due_jobs(jobs) == ["second"]


# --------------------------------------------------------------------------- #
# Locks
# --------------------------------------------------------------------------- #


def test_another_process_running_the_jobs_means_standing_down(db):
    job = Counting()
    with backfill.ingest_lock(wait=True, key=JOBS_LOCK_KEY):
        assert run_due_jobs({"a": nightly("a", job)}) is None
    assert job.calls == 0 and runs(db) == []


def test_a_refresh_in_progress_does_not_hold_the_jobs_up(db):
    job = Counting()
    with backfill.ingest_lock(wait=True):  # the ingest lock, not the jobs'
        assert run_due_jobs({"a": nightly("a", job)}) == ["a"]
    assert job.calls == 1


# --------------------------------------------------------------------------- #
# The real jobs
# --------------------------------------------------------------------------- #


def test_ghosting_runs_from_the_scheduler(client, db, monkeypatch):
    seed([make_row("a", "Intern A", "Co A")])
    headers = register(client)
    onboard(client, headers)
    applied = client.post(
        "/applications",
        json={"posting_id": "simplify:a", "applied_at": "2026-09-01T12:00:00Z"},
        headers=headers,
    )
    assert applied.status_code == 201, applied.text

    assert "ghost" in run_due_jobs()
    db.expire_all()
    assert db.get(Application, applied.json()["id"]).status == "ghosted"
    (run,) = [r for r in runs(db) if r.job == "ghost"]
    assert (run.affected, run.error) == (1, None)


def test_ghosting_is_registered_nightly():
    assert ingest_scheduler.JOBS["ghost"].every == timedelta(hours=24)


@pytest.mark.parametrize(
    ("setting", "job"),
    [
        ("GHOST_INTERVAL_HOURS", "ghost"),
        ("RETENTION_INTERVAL_HOURS", "chat_retention"),
        ("ENRICH_INTERVAL_HOURS", "enrich_companies"),
    ],
)
def test_each_interval_is_a_setting(monkeypatch, setting, job):
    """Read when the module loads, as the other settings are."""
    import importlib

    monkeypatch.setenv(setting, "6")
    try:
        importlib.reload(config)
        jobs = importlib.reload(ingest_scheduler).JOBS
        assert jobs[job].every == timedelta(hours=6)
    finally:
        monkeypatch.delenv(setting)
        importlib.reload(config)
        importlib.reload(ingest_scheduler)


# --------------------------------------------------------------------------- #
# The loop
# --------------------------------------------------------------------------- #


def test_the_loop_runs_the_jobs_even_when_the_refresh_fails(monkeypatch):
    monkeypatch.setattr(config, "INGEST_CHECK_MINUTES", 0)
    jobs_ran = threading.Event()

    def refresh():
        raise RuntimeError("the database is down at 3 a.m.")

    monkeypatch.setattr(ingest_scheduler, "run_due", refresh)
    monkeypatch.setattr(ingest_scheduler, "run_due_jobs", jobs_ran.set)

    async def one_round():
        task = asyncio.create_task(ingest_scheduler._loop())
        for _ in range(100):
            if jobs_ran.is_set():
                break
            await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(one_round())
    assert jobs_ran.is_set()
