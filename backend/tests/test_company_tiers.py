"""Company sizes: the band rule, the nightly job against a fake Wikidata, and
the two places the assistant reads the result."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app import config
from app.models import Company, JobRun, MatchScore, Posting
from app.services import company_tiers, wikidata
from app.services.ingest_scheduler import JOBS, run_due_jobs
from app.sources import base
from tests.conftest import make_row, onboard, register, run_tool, seed

NOW = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)


def entity(label, employees=None, *, aliases=(), industry=None, claims=None):
    if claims is None:
        claims = [headcount(employees)] if employees is not None else []
    out = {
        "labels": {"en": {"value": label}},
        # As the API writes them: an empty map is a list.
        "aliases": {"en": [{"value": a} for a in aliases]} if aliases else [],
        "claims": {"P1128": claims} if claims else [],
    }
    if industry:
        out["claims"]["P452"] = [{"mainsnak": {"datavalue": {"value": {"id": industry}}}}]
    return out


def headcount(n, when=None, rank="normal"):
    claim = {"mainsnak": {"datavalue": {"value": {"amount": f"+{n}"}}}, "rank": rank}
    if when:
        claim["qualifiers"] = {"P585": [{"datavalue": {"value": {"time": f"+{when}T00:00:00Z"}}}]}
    return claim


class FakeWikidata:
    """Answers by company name: a list of (qid, entity), or an exception, or
    a raw response."""

    def __init__(self):
        self.companies: dict = {}
        self.labels = {"Q900": "software industry"}
        self.asked: list[str] = []
        self.agents: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params
        self.agents.add(request.headers["user-agent"])
        if q["action"] == "wbsearchentities":
            self.asked.append(q["search"])
            answer = self.companies.get(q["search"], [])
            if isinstance(answer, Exception):
                raise answer
            if isinstance(answer, httpx.Response):
                return answer
            return httpx.Response(200, json={"search": [{"id": qid} for qid, _ in answer]})
        ids = q["ids"].split("|")
        known = {qid: e for a in self.companies.values() if isinstance(a, list) for qid, e in a}
        labels = {i: {"labels": {"en": {"value": v}}} for i, v in self.labels.items()}
        return httpx.Response(200, json={"entities": {i: (known | labels).get(i, {}) for i in ids}})


@pytest.fixture()
def web(monkeypatch):
    fake = FakeWikidata()
    transport = httpx.MockTransport(fake)
    monkeypatch.setattr(
        company_tiers,
        "httpx",
        SimpleNamespace(
            HTTPError=httpx.HTTPError,
            Client=lambda timeout, headers: httpx.Client(transport=transport, headers=headers),
        ),
    )
    monkeypatch.setattr(config, "WIKIDATA_CONTACT", "https://example.com/contact")
    monkeypatch.setattr(company_tiers, "PAUSE_S", 0)
    monkeypatch.setattr(company_tiers, "known_employers", lambda: {"seeded": 60_000})
    return fake


def add(db, *names, **values) -> None:
    for name in names:
        row = Company(name=name, normalized_name=base.normalize_company(name))
        for key, value in values.items():
            setattr(row, key, value)
        db.add(row)
    db.commit()


def get(db, name) -> Company:
    db.expire_all()
    return db.scalar(select(Company).where(Company.name == name))


# --------------------------------------------------------------------------- #
# The rule and the seed file
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("employees", "tier"),
    [
        (50_000, "mega"),
        (49_999, "large"),
        (5_000, "large"),
        (4_999, "mid"),
        (500, "mid"),
        (499, "small"),
        (0, "small"),
        (-1, None),
        (None, None),
    ],
)
def test_tier_boundaries(employees, tier):
    assert company_tiers.tier_for(employees) == tier


def test_the_seed_file_is_keyed_the_way_companies_are():
    lines = company_tiers.SEED_FILE.read_text().splitlines()
    known = company_tiers.known_employers()
    assert lines[0] == "normalized_name,employees"
    assert len(known) == len(lines) - 1 >= 150, "a name is listed twice"
    # A key ingest would never write is a row that never matches.
    assert [k for k in known if base.normalize_company(k) != k] == []
    assert all(n > 0 for n in known.values())


def test_a_seeded_company_is_sized_at_once_without_the_network(db, web):
    add(db, "Seeded Inc.")
    assert company_tiers.enrich_companies(db, NOW) == 1
    row = get(db, "Seeded Inc.")
    assert (row.employee_count, row.tier, row.enriched_at) == (60_000, "mega", NOW)
    assert web.asked == []


def test_without_a_contact_only_the_seed_is_applied(db, web, monkeypatch):
    monkeypatch.setattr(config, "WIKIDATA_CONTACT", "")
    add(db, "Seeded", "Acme")
    assert company_tiers.enrich_companies(db, NOW) == 1
    assert get(db, "Seeded").tier == "mega"
    assert get(db, "Acme").enriched_at is None and web.asked == []


# --------------------------------------------------------------------------- #
# Wikidata
# --------------------------------------------------------------------------- #


def test_a_company_is_sized_from_wikidata(db, web):
    add(db, "Acme, Inc.")
    web.companies["Acme, Inc."] = [("Q7", entity("Acme", 7_000, industry="Q900"))]
    assert company_tiers.enrich_companies(db, NOW) == 1
    row = get(db, "Acme, Inc.")
    assert (row.employee_count, row.tier, row.wikidata_id) == (7_000, "large", "Q7")
    assert (row.industry, row.enriched_at) == ("software industry", NOW)
    assert web.agents == {"StEP1/1.0 (https://example.com/contact)"}


def test_unknown_to_wikidata_is_settled_and_not_asked_again(db, web):
    add(db, "Nobody")
    company_tiers.enrich_companies(db, NOW)
    row = get(db, "Nobody")
    assert row.enriched_at == NOW and row.tier is None
    assert company_tiers.queue(db, NOW + timedelta(days=1), 10) == []
    company_tiers.enrich_companies(db, NOW + timedelta(days=1))
    assert web.asked == ["Nobody"]


def test_a_top_hit_with_another_name_is_rejected(db, web):
    add(db, "Jane Street", "Other")
    web.companies["Jane Street"] = [
        ("Q1", entity("Jane Street, Brisbane", 9_000)),
        ("Q2", entity("JSC", 3_000, aliases=["Jane Street"])),
    ]
    web.companies["Other"] = [("Q3", entity("Another", 9_000))]
    company_tiers.enrich_companies(db, NOW)
    assert get(db, "Jane Street").wikidata_id == "Q2"  # by its alias
    assert get(db, "Other").tier is None


def test_the_right_name_without_a_headcount_is_rejected(db, web):
    add(db, "Acme")
    web.companies["Acme"] = [("Q1", entity("Acme"))]
    company_tiers.enrich_companies(db, NOW)
    assert (get(db, "Acme").tier, get(db, "Acme").wikidata_id) == (None, None)


def test_the_latest_headcount_wins_and_unusable_ones_are_skipped(db, web):
    add(db, "Acme")
    claims = [
        headcount(900_000, "2024-01-01", rank="deprecated"),
        {"mainsnak": {"snaktype": "novalue"}},
        headcount(10),
        headcount(6_000, "2023-01-01"),
        headcount(4_000, "2019-01-01"),
    ]
    web.companies["Acme"] = [("Q1", entity("Acme", claims=claims))]
    company_tiers.enrich_companies(db, NOW)
    assert get(db, "Acme").employee_count == 6_000


def test_a_stale_seed_gives_way_to_wikidata_but_not_to_silence(db, web):
    old = NOW - timedelta(days=config.ENRICH_REFRESH_DAYS + 1)
    add(db, "Seeded", "Quiet", employee_count=60_000, tier="mega", enriched_at=old)
    web.companies["Seeded"] = [("Q1", entity("Seeded", 40_000))]
    company_tiers.enrich_companies(db, NOW)
    assert (get(db, "Seeded").employee_count, get(db, "Seeded").tier) == (40_000, "large")
    assert (get(db, "Quiet").tier, get(db, "Quiet").enriched_at) == ("mega", NOW)


# --------------------------------------------------------------------------- #
# Failures, the cap and the order
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectTimeout("no route"),
        httpx.Response(429),
        httpx.Response(200, json={"error": {"code": "maxlag"}}),
        httpx.Response(200, text="<html>"),
    ],
    ids=["timeout", "429", "error-with-a-200", "not-json"],
)
def test_one_failed_lookup_is_left_for_next_time_and_the_rest_are_kept(db, web, failure):
    add(db, "Bad", "Good")
    web.companies["Bad"] = failure
    web.companies["Good"] = [("Q1", entity("Good", 600))]
    assert company_tiers.enrich_companies(db, NOW) == 1
    assert get(db, "Bad").enriched_at is None
    assert get(db, "Good").tier == "mid"
    assert [c.name for c in company_tiers.queue(db, NOW, 10)] == ["Bad"]


def test_asked_to_slow_down_it_waits_and_asks_once_more(db, web, monkeypatch):
    waits = []
    monkeypatch.setattr(base.cancel, "wait", lambda s: waits.append(s) or False)
    answers = [httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(200, json={})]
    client = httpx.Client(transport=httpx.MockTransport(lambda _: answers.pop(0)))
    assert wikidata.lookup(client, "Acme", "acme", base.normalize_company) is None
    assert waits == [8] and answers == []


def test_wikidata_being_down_is_a_failed_run_that_keeps_every_size(db, web):
    old = NOW - timedelta(days=config.ENRICH_REFRESH_DAYS + 1)
    add(db, "Big", employee_count=80_000, tier="mega", enriched_at=old)
    add(db, "Seeded", *(f"Co {n}" for n in range(20)))
    for name in ["Big", *(f"Co {n}" for n in range(20))]:
        web.companies[name] = httpx.ConnectTimeout("no route")
    assert "enrich_companies" in run_due_jobs()
    run = db.scalar(select(JobRun).where(JobRun.job == "enrich_companies"))
    assert run.error.startswith("ConnectTimeout") and run.finished_at is not None
    assert len(web.asked) == company_tiers.GIVE_UP_AFTER  # not a timeout for each of them
    assert get(db, "Big").tier == "mega" and get(db, "Seeded").tier == "mega"
    # Not a success, so it is due again at the next check.
    assert run_due_jobs() == ["enrich_companies"]


def test_the_job_is_nightly_and_in_the_ledger(db, web):
    add(db, "Seeded")
    assert JOBS["enrich_companies"].every == timedelta(hours=24)
    run_due_jobs()
    run = db.scalar(select(JobRun).where(JobRun.job == "enrich_companies"))
    assert (run.affected, run.error) == (1, None)


def test_a_run_never_looks_up_more_than_the_batch(db, web, monkeypatch):
    monkeypatch.setattr(config, "ENRICH_BATCH", 3)
    add(db, *(f"Co {n}" for n in range(8)))
    assert company_tiers.enrich_companies(db, NOW) == 3
    assert len(web.asked) == 3


def test_employers_with_an_open_posting_are_looked_up_first(db, web):
    add(db, "Long Gone")
    seed([make_row("a", "Intern A", "Hiring Now")])
    assert [c.name for c in company_tiers.queue(db, NOW, 10)] == ["Hiring Now", "Long Gone"]


def test_shutting_down_stops_between_lookups_and_keeps_what_is_done(db, web, monkeypatch):
    add(db, "One", "Two")
    real = wikidata.lookup

    def then_sigterm(*args):
        base.cancel.set()
        return real(*args)

    monkeypatch.setattr(wikidata, "lookup", then_sigterm)
    with pytest.raises(base.Cancelled):
        company_tiers.enrich_companies(db, NOW)
    assert get(db, "One").enriched_at == NOW and get(db, "Two").enriched_at is None


# --------------------------------------------------------------------------- #
# What the assistant reads
# --------------------------------------------------------------------------- #


@pytest.fixture()
def sized(client, db):
    """Two people on one board: Ada's feed is software, Bea's is marketing."""
    seed(
        [
            make_row("big", "Software Engineer Intern", "Mega Corp"),
            make_row("big2", "Marketing Intern", "Mega Corp"),
            make_row("mid", "Software Engineer Intern", "Mid 100% Co"),
            make_row("none", "Software Engineer Intern", "Unsized"),
            make_row("shut", "Software Engineer Intern", "Shut Corp", active=False),
        ]
    )
    for name, n in (("Mega Corp", 90_000), ("Mid 100% Co", 900), ("Shut Corp", 99_000)):
        row = db.scalar(select(Company).where(Company.name == name))
        row.employee_count, row.tier = n, company_tiers.tier_for(n)
    db.commit()
    ids = []
    for email in ("ada@example.com", "bea@example.com"):
        headers = register(client, email=email)
        onboard(client, headers)
        client.get("/feed", headers=headers)
        ids.append(client.get("/me", headers=headers).json()["id"])
    ada, bea = ids
    # Split the board: neither has a score for the other's postings.
    owner = {"big": ada, "mid": ada, "none": ada, "big2": bea}
    db.query(MatchScore).delete()
    for source_id, user_id in owner.items():
        posting = db.scalar(select(Posting).where(Posting.source_id == source_id))
        posting.verticals = ["tech"]
        db.add(
            MatchScore(
                user_id=user_id, posting_id=posting.id, score=50, reasons=[], profile_version=1
            )
        )
    db.commit()
    return SimpleNamespace(ada=ada, bea=bea)


def test_top_employers_are_largest_first_and_all_hiring(db, sized):
    data, ok = run_tool(db, sized.ada, "list_top_employers")
    assert ok
    rows = [(e["company"], e["tier"], e["open_postings"]) for e in data["employers"]]
    # Shut Corp is the largest and has nothing open. No size sorts last.
    assert rows == [("Mega Corp", "mega", 2), ("Mid 100% Co", "mid", 1), ("Unsized", None, 1)]


def test_top_employers_filters_and_limit(db, sized):
    def names(**args):
        data, ok = run_tool(db, sized.ada, "list_top_employers", args)
        assert ok, data
        return [e["company"] for e in data["employers"]]

    assert names(tier="mid") == ["Mid 100% Co"]
    assert names(limit=1) == ["Mega Corp"]
    assert names(vertical="business") == []
    assert run_tool(db, sized.ada, "list_top_employers", {"limit": 26})[1] is False
    assert run_tool(db, sized.ada, "list_top_employers", {"tier": "huge"})[1] is False


@pytest.mark.parametrize("args", [{"company": "mega"}, {"tier": "mega"}])
def test_size_filters_narrow_the_callers_own_feed_and_never_widen_it(db, sized, args):
    def found(user_id, **filters):
        data, ok = run_tool(db, user_id, "search_feed", filters)
        assert ok, data
        assert data["count"] == len(data["postings"])
        return {p["posting_id"] for p in data["postings"]}

    # Mega Corp has a posting in each feed; each person gets only their own.
    assert found(sized.ada, **args) == {"simplify:big"} < found(sized.ada)
    assert found(sized.bea, **args) == {"simplify:big2"} == found(sized.bea)


def test_company_filter_takes_wildcards_literally(db, sized):
    def count(company):
        return run_tool(db, sized.ada, "search_feed", {"company": company})[0]["count"]

    assert count("100%") == 1 and count("%") == 1 and count("_") == 0
    assert count("mega' OR 1=1 --") == 0
