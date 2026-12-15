"""One job across a tech list and a business list: shown once, by the list
that links straight to the employer, in every feed any copy belongs to. And
the feed's vertical filter applies to the copy that is shown."""

from __future__ import annotations

from dataclasses import replace

from app.database import SessionLocal
from app.models import Posting
from app.sources import coawp, simplify
from app.sources.backfill import ingest
from app.sources.base import NormalizedPosting
from app.sources.table_sources import JobrightMarketingSource
from tests.conftest import make_row, onboard, register

BUSINESS_PROFILE = {
    "verticals": ["business"],
    "interests": [
        {"role": "marketing_brand", "rank": 1},
        {"role": "ib_mna", "rank": 2},
        {"role": "accounting_audit_tax", "rank": 3},
    ],
}


def load(source_cls, rows: list[NormalizedPosting]) -> None:
    class Fixed(source_cls):
        def fetch(self):
            return rows

    with SessionLocal() as db:
        result = ingest(db, Fixed(), postings=rows)
    assert result.error is None, result.error


def from_coawp(source_id: str, title: str, category: str, url: str) -> NormalizedPosting:
    row = {
        "id": source_id, "company": "Acme", "title": title, "category": category,
        "terms": ["Summer 2027"], "locations": ["Washington, DC"], "work_mode": "onsite",
        "posted": "2026-12-10", "apply_url": url, "majors": [],
    }  # fmt: skip
    return coawp.normalize(row)


def from_simplify(source_id: str, title: str, url: str) -> NormalizedPosting:
    return replace(simplify.normalize_row(make_row(source_id, title, "Acme")), url=url)


def from_jobright(source_id: str, title: str) -> NormalizedPosting:
    return replace(
        from_coawp(source_id, title, "marketing_communications", "https://x.example"),
        source="jobright_marketing",
        source_id=source_id,
        url=f"https://jobright.ai/jobs/info/{source_id}",
        roles=["marketing_brand"],
    )


def shown(db, source: str, source_id: str) -> Posting:
    p = db.query(Posting).filter_by(source=source, source_id=source_id).one()
    canonical = db.get(Posting, p.canonical_id) if p.canonical_id else p
    return canonical


def ids(client, headers, **params) -> list[str]:
    body = client.get("/feed", params={"page_size": 100} | params, headers=headers).json()
    return sorted(i["id"] for i in body["items"])


def test_coawp_and_jobright_copies_collapse_and_the_direct_link_wins(client):
    load(JobrightMarketingSource, [from_jobright("j1", "Brand Marketing Intern")])
    load(
        coawp.CoawpSource,
        [from_coawp("c1", "Brand Marketing Intern", "marketing_communications",
                    "https://acme.wd1.myworkdayjobs.com/job/1")],
    )  # fmt: skip
    headers = register(client)
    onboard(client, headers, **BUSINESS_PROFILE)
    items = client.get("/feed", headers=headers).json()["items"]
    assert [i["id"] for i in items] == ["coawp:c1"]
    assert items[0]["via"] is None  # straight to the employer, so no redirect warning
    with SessionLocal() as db:
        assert shown(db, "jobright_marketing", "j1").source == "coawp"


def test_the_shown_copy_carries_every_copys_verticals(client):
    url = "https://jobs.acme.com/1"
    # The same link: Simplify, a tech list, has it as a software role; coawp
    # files it under capital markets. Simplify's copy is shown (the more
    # structured list), and it is now in both feeds.
    load(simplify.SimplifySource, [from_simplify("s1", "Software Engineer Intern", url)])
    load(
        coawp.CoawpSource,
        [from_coawp("c1", "Capital Markets Summer Analyst", "capital_markets", url)],
    )
    with SessionLocal() as db:
        top = shown(db, "coawp", "c1")
        assert (top.source, top.verticals) == ("simplify", ["tech", "business"])
        # Each other copy keeps its own.
        assert db.query(Posting).filter_by(source="coawp").one().verticals == ["business"]

    business = register(client, email="biz@umd.edu")
    onboard(client, business, **BUSINESS_PROFILE)
    assert ids(client, business) == ["simplify:s1"]
    card = client.get("/feed", headers=business).json()["items"][0]
    assert card["verticals"] == ["tech", "business"]  # the "both" badge reads this


def test_a_copy_closing_takes_its_verticals_with_it(client):
    url = "https://jobs.acme.com/2"
    load(simplify.SimplifySource, [from_simplify("s2", "Software Engineer Intern", url)])
    load(coawp.CoawpSource, [from_coawp("c2", "Software Engineer Intern", "capital_markets", url)])
    # The coawp copy drops off coawp's list: an empty fetch is refused as a
    # broken upstream, so it is closed by a fetch that has something else.
    load(
        coawp.CoawpSource,
        [from_coawp("c3", "Audit Intern", "accounting", "https://jobs.acme.com/3")],
    )
    with SessionLocal() as db:
        assert db.query(Posting).filter_by(source="coawp", source_id="c2").one().active is False
        assert db.query(Posting).filter_by(source="simplify", source_id="s2").one().verticals == [
            "tech"
        ]


def test_the_vertical_filter_narrows_within_the_students_own(client):
    load(
        simplify.SimplifySource,
        [from_simplify("s1", "Software Engineer Intern", "https://a.example/1")],
    )
    load(coawp.CoawpSource, [from_coawp("c1", "Audit Intern", "accounting", "https://a.example/2")])
    both = register(client)
    onboard(client, both, verticals=["tech", "business"],
            interests=[{"role": "software", "rank": 1}, {"role": "accounting_audit_tax", "rank": 2},
                       {"role": "ib_mna", "rank": 3}])  # fmt: skip
    assert ids(client, both) == ["coawp:c1", "simplify:s1"]
    assert ids(client, both, vertical="tech") == ["simplify:s1"]
    assert ids(client, both, vertical="business") == ["coawp:c1"]

    tech = register(client, email="tech@umd.edu")
    onboard(client, tech)  # the standard profile: tech only
    assert ids(client, tech) == ["simplify:s1"]
    # Asking for a feed you did not choose shows nothing, not someone else's.
    assert ids(client, tech, vertical="business") == []
    assert client.get("/feed", params={"vertical": "finance"}, headers=tech).status_code == 422


def test_a_profile_must_keep_at_least_one_vertical(client):
    headers = register(client)
    body = onboard(client, headers)
    r = client.put("/profile", json=body | {"verticals": []}, headers=headers)
    assert r.status_code == 422
    r = client.put("/profile", json=body | {"verticals": ["finance"]}, headers=headers)
    assert r.status_code == 422
    assert client.get("/profile", headers=headers).json()["verticals"] == ["tech"]
