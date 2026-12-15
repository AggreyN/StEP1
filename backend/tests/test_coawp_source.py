"""coawp and Sifter, against committed fixtures, never the network."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.sources import coawp, sifter

SAMPLE = json.loads((Path(__file__).parent / "fixtures/sources/coawp_sample.json").read_text())


def by_title(postings, title):
    (found,) = [p for p in postings if p.title == title]
    return found


def test_coawp_normalizes_its_own_shape():
    parsed = coawp.parse(SAMPLE)
    # The two malformed rows (no id; a javascript: link) are dropped.
    assert len(parsed) == len(SAMPLE) - 2
    p = by_title(parsed, "Underwriting, Intern")
    assert p.source == "coawp" and p.source_id == SAMPLE[6]["id"]
    assert p.company_name == "W.R. Berkley"
    assert p.category == "actuarial_insurance"
    assert p.roles == ["actuarial_insurance"]
    assert p.url.startswith("https://careers-berkley.icims.com/")  # straight to the employer
    assert p.kind == "internship"
    assert p.date_posted is not None and p.date_posted.tzinfo is UTC
    assert p.raw["majors"]  # kept for audit


def test_co_ops_are_internships_and_remote_is_read_from_work_mode():
    parsed = coawp.parse(SAMPLE)
    assert {p.kind for p in parsed} == {"internship"}
    remote = [r for r in SAMPLE if r.get("work_mode") == "remote"]
    assert remote and all(by_title(parsed, r["title"]).is_remote for r in remote)


def test_only_terms_in_the_apps_spelling_are_kept():
    parsed = coawp.parse(SAMPLE)
    later = [r for r in SAMPLE if "Summer 2028" in r.get("terms", [])]
    assert later and "Summer 2028" in by_title(parsed, later[0]["title"]).terms
    assert coawp.normalize(SAMPLE[0] | {"terms": ["Summer 2027", "sometime"]}).terms == [
        "Summer 2027"
    ]


def test_fetch_keeps_only_what_a_feed_would_show():
    """Civil engineering, nursing and teaching are in coawp, and in neither
    feed: they are not stored, so they swell no count and no search."""
    kept = {p.title for p in coawp.CoawpSource().in_scope(coawp.parse(SAMPLE))}
    assert "Civil Engineering, Co-op" not in kept
    assert "Nurse Extern" not in kept
    assert "Assistant Summer Program Coordinator, Intern" not in kept
    # Business by category, tech by role, and banking & advisory by category
    # even where the title names no family.
    assert {"Underwriting, Intern", "Electrical Engineering, Intern"} <= kept
    assert {"Wealth Management, Intern", "Financial Planning, Intern"} <= kept


def test_not_a_list_is_an_error_not_an_empty_board():
    with pytest.raises(ValueError):
        coawp.parse({"listings": []})


# --------------------------------------------------------------------------- #
# Sifter. Invented rows in its published shape: its data carries no licence,
# so none of it is committed here.
# --------------------------------------------------------------------------- #

TODAY = date(2026, 12, 15)


def job(**over) -> dict:
    return {
        "firm": "Example Capital",
        "role": "2028 Summer Analyst",
        "kind": "internship",
        "area": "investment_banking",
        "location": "New York, NY",
        "class_years": [2029],
        "deadline": "2027-01-31",
        "opened_on": "2026-12-01",
        "pay": {"min": 110000, "max": 110000, "per": "year"},
        "summer": "2028",
        "apply_url": "https://example.wd1.myworkdayjobs.com/campus/job/1",
        "page": "https://sifter.finance/jobs/role/example-capital-2028-summer-analyst-ab12",
    } | over


def test_sifter_carries_class_years_deadlines_and_the_area():
    (p,) = sifter.parse({"jobs": [job()]}, TODAY)
    assert p.source == "sifter"
    assert p.source_id == "example-capital-2028-summer-analyst-ab12"
    assert p.roles == ["ib_mna"]  # "Summer Analyst" alone says nothing; the area does
    assert p.class_of == [2029]
    assert p.apply_deadline == date(2027, 1, 31)
    assert p.terms == ["Summer 2028"]
    assert p.date_posted == datetime(2026, 12, 1, tzinfo=UTC)
    assert (p.salary_min, p.salary_max, p.salary_unit) == (
        Decimal("110000"),
        Decimal("110000"),
        "year",
    )
    assert p.active


def test_sifter_rows_past_their_deadline_are_closed_and_full_time_is_new_grad():
    closed, rolling, grad = sifter.parse(
        {
            "jobs": [
                job(deadline="2026-12-01"),
                job(deadline=None, page="https://sifter.finance/jobs/role/x-2"),
                job(kind="full_time", page="https://sifter.finance/jobs/role/x-3"),
            ]
        },
        TODAY,
    )
    assert not closed.active
    assert rolling.active and rolling.apply_deadline is None
    assert grad.kind == "new_grad"


def test_sifter_leaves_out_pay_it_would_have_to_guess_at():
    (p,) = sifter.parse({"jobs": [job(pay={"min": 1500, "max": 1500, "per": "week"})]}, TODAY)
    assert p.salary_min is None and p.salary_unit is None


def test_sifter_is_off_unless_switched_on():
    from app.sources.backfill import ALL_SOURCES, SOURCES

    assert "sifter" in ALL_SOURCES and "sifter" not in SOURCES
