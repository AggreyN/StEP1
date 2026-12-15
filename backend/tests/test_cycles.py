"""Two recruiting cycles at once. Business recruiting runs a year or more
ahead of tech, so a sophomore and a junior are shopping different pools at
the same moment, and early programs are the sophomore's way in."""

from __future__ import annotations

from datetime import date

from app.database import SessionLocal
from app.services.matching import CLASS_ADJACENT, CLASS_EXACT, W_EARLY
from app.sources import sifter
from app.sources.backfill import ingest
from app.sources.eligibility import academic_year_end, is_early_program, is_underclass
from tests.conftest import onboard, register
from tests.test_coawp_source import job
from tests.test_matching import posting, student

# Relative to now, so the test does not go stale each August.
SENIOR = academic_year_end()
JUNIOR, SOPHOMORE, FRESHMAN = SENIOR + 1, SENIOR + 2, SENIOR + 3


def load_sifter(*rows: dict) -> None:
    parsed = sifter.parse({"jobs": list(rows)})

    class Fixed(sifter.SifterSource):
        def fetch(self):
            return parsed

    with SessionLocal() as db:
        assert ingest(db, Fixed(), postings=parsed).error is None


def business_student(client, email: str, grad_year: int) -> dict:
    headers = register(client, email=email)
    onboard(
        client, headers, verticals=["business"], grad_year=grad_year, target_terms=[],
        interests=[{"role": "ib_mna", "rank": 1}, {"role": "asset_wealth_mgmt", "rank": 2},
                   {"role": "corporate_finance_fpa", "rank": 3}],
    )  # fmt: skip
    return headers


def feed(client, headers) -> dict[str, list[str]]:
    items = client.get("/feed?page_size=100", headers=headers).json()["items"]
    return {i["title"]: [r["code"] for r in i["reasons"]] for i in items}


def test_a_sophomore_and_a_junior_see_different_boards(client):
    load_sifter(
        job(role="Sophomore Insight Program", class_years=[FRESHMAN], summer=None,
            page="https://sifter.finance/jobs/role/early",
            apply_url="https://jobs.example.com/early"),
        job(role="Summer Analyst", class_years=[SENIOR], summer=None,
            page="https://sifter.finance/jobs/role/senior",
            apply_url="https://jobs.example.com/senior"),
        job(role="Investment Banking Summer Analyst", class_years=[], summer=None,
            page="https://sifter.finance/jobs/role/anyone",
            apply_url="https://jobs.example.com/anyone"),
    )  # fmt: skip
    sophomore = feed(client, business_student(client, "soph@umd.edu", SOPHOMORE))
    junior = feed(client, business_student(client, "junior@umd.edu", JUNIOR))

    # A class two years away is filtered out; a neighbouring one is in.
    assert set(sophomore) == {"Sophomore Insight Program", "Investment Banking Summer Analyst"}
    assert set(junior) == {"Summer Analyst", "Investment Banking Summer Analyst"}
    # The early program is weighted up, for the sophomore only.
    assert "early" in sophomore["Sophomore Insight Program"]
    assert "class_of" in sophomore["Sophomore Insight Program"]
    # No class declared: open to both, and no class points either way.
    assert "class_of" not in junior["Investment Banking Summer Analyst"]


def test_class_year_points():
    me = student(grad_year=SOPHOMORE)
    exact = score(posting(class_of=[SOPHOMORE]), me)
    near = score(posting(class_of=[JUNIOR]), me)
    assert exact.breakdown["class_of"] == (CLASS_EXACT, 15)
    assert near.breakdown["class_of"] == (CLASS_ADJACENT, 15)
    assert [r for r in near.reasons if r["code"] == "class_of"][0]["detail"] == f"Class of {JUNIOR}"
    # Not earnable without a declared class: the posting is not charged for it.
    assert "class_of" not in score(posting(), me).breakdown


def test_early_programs_only_ever_add():
    early = posting(early_insight=True)
    assert score(early, student(grad_year=SOPHOMORE)).breakdown["early"] == (W_EARLY, W_EARLY)
    # Past sophomore year it is simply not a component: no penalty.
    assert "early" not in score(early, student(grad_year=JUNIOR)).breakdown
    plain = score(posting(), student(grad_year=SOPHOMORE))
    assert score(early, student(grad_year=SOPHOMORE)).score >= plain.score


def test_who_counts_as_an_underclassman():
    december = date(2026, 12, 15)
    assert academic_year_end(december) == 2027
    assert academic_year_end(date(2027, 7, 31)) == 2027
    assert academic_year_end(date(2027, 8, 1)) == 2028
    assert not is_underclass(2028, december)  # junior
    assert is_underclass(2029, december)  # sophomore
    assert not is_underclass(None, december)


def test_early_programs_by_name_and_by_class():
    december = date(2026, 12, 15)
    for title in [
        "Sophomore Summer Analyst Program",
        "Goldman Sachs Possibilities Summit",
        "Spring Week 2027",
        "Early Insight Program - Markets",
        "First-Year Explore Program Engineering Intern",
        "Emerging Leaders Program, Intern",
    ]:
        assert is_early_program(title, [], december), title
    for title in [
        "Consumer Insights Analyst Intern",  # an insights team, not an insight week
        "First Year Analyst",  # a full-time graduate role at a bank
        "PhD Research Fellowship",
    ]:
        assert not is_early_program(title, [], december), title
    assert is_early_program("Summer Analyst", [2029], december)
    assert not is_early_program("Summer Analyst", [2028, 2029], december)


def score(row, me):
    from datetime import UTC, datetime

    from app.services.matching import score_posting

    return score_posting(row, me, datetime.now(UTC))
