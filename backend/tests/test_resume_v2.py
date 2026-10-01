"""Resumes, version 2 of the owner's skill: bullets apart from lines, skill
names bolded in bullets, and previews."""

from __future__ import annotations

import io

import pytest
from sqlalchemy import text

from app import config
from app.database import SessionLocal
from app.ratelimit import limiter
from app.services import resume_render, tailor
from app.services.resume_render import bold_skills, skill_terms
from tests.conftest import base_resume, register, resume_doc


def skills_doc(*lines: str) -> dict:
    return {"sections": [{"title": "Technical Skills", "entries": [{"lines": list(lines)}]}]}


# --------------------------------------------------------------------------- #
# skill_terms
# --------------------------------------------------------------------------- #


def test_skill_terms_split_and_label():
    terms = skill_terms(
        skills_doc(
            "**Languages:** Python, SQL (PostgreSQL), R",
            "Tools: Git/GitHub, Microsoft Excel/Office, Tableau",
        )
    )
    assert terms == {
        "Python", "SQL", "PostgreSQL", "R",
        "Git/GitHub", "Git", "GitHub",
        "Microsoft Excel/Office", "Microsoft Excel", "Excel/Office", "Excel", "Office",
        "Tableau",
    }  # fmt: skip


def test_skill_terms_only_from_skills_sections():
    doc = skills_doc("Languages: Python")
    doc["sections"].append(
        {"title": "Experience", "entries": [{"heading": "X", "lines": ["Coursework: Java"]}]}
    )
    assert skill_terms(doc) == {"Python"}
    assert skill_terms({"sections": []}) == set()


# --------------------------------------------------------------------------- #
# bold_skills, from its docstring's own rules
# --------------------------------------------------------------------------- #

TERMS = {"Python", "SQL", "PostgreSQL", "AWS", "GovCloud", "Claude", "Machine Learning", "R"}


@pytest.mark.parametrize(
    "bullet, bolded",
    [
        # Single words match case-sensitively.
        ("Built ETL in Python and SQL", "Built ETL in **Python** and **SQL**"),
        ("Wrote python scripts", "Wrote python scripts"),
        # Phrases match case-insensitively.
        ("Applied machine learning to churn", "Applied **machine learning** to churn"),
        # Followed by a capitalized word that is not a skill: left alone.
        ("Used Claude Code to review PRs", "Used Claude Code to review PRs"),
        # Followed by one that is: both bolded, and the bolds merge.
        ("Deployed on AWS GovCloud for a client", "Deployed on **AWS GovCloud** for a client"),
        # Already bold: untouched, nothing doubled.
        ("Kept **Python** as is", "Kept **Python** as is"),
        # Never inside another word.
        (
            "Wrote Pythonic code and PostgreSQL views",
            "Wrote Pythonic code and **PostgreSQL** views",
        ),
        ("Ran R scripts on R&D data", "Ran **R** scripts on **R**&D data"),
        ("Nothing to bold here", "Nothing to bold here"),
    ],
)
def test_bold_skills(bullet, bolded):
    assert bold_skills(bullet, TERMS) == bolded


def test_bold_skills_without_terms_changes_nothing():
    assert bold_skills("Python and SQL", set()) == "Python and SQL"


# --------------------------------------------------------------------------- #
# Bullets and lines
# --------------------------------------------------------------------------- #


def test_bullets_are_bounded_like_lines(client, auth):
    for bullets in (["x"] * 13, ["x" * 301], ["a\x00b"]):
        doc = resume_doc()
        doc["sections"][0]["entries"][0]["bullets"] = bullets
        r = client.post("/resumes", json={"name": "x", "doc": doc}, headers=auth)
        assert r.status_code == 422 and r.json()["detail"].startswith("doc.sections"), r.json()


def test_both_default_to_empty(client, auth):
    doc = {"name": "Ada", "sections": [{"title": "Experience", "entries": [{"heading": "X"}]}]}
    r = client.post("/resumes", json={"name": "x", "doc": doc}, headers=auth)
    entry = r.json()["doc"]["sections"][0]["entries"][0]
    assert entry["lines"] == [] and entry["bullets"] == []


def test_documents_stored_before_bullets_read_back_with_bullets(client, auth):
    """The old rule: an entry with a heading rendered its lines as bullets.
    Stored that way, it reads back with them as bullets; an entry without a
    heading keeps its lines."""
    saved = client.post("/resumes", json={"name": "Old", "doc": resume_doc()}, headers=auth).json()
    client.put("/resume/base", json=base_resume(), headers=auth)
    legacy = {
        "name": "Ada Lovelace",
        "contact": ["ada@umd.edu"],
        "sections": [
            {"title": "Experience", "entries": [
                {"heading": "Example Corp", "right": "2026", "sub": "", "sub_right": "",
                 "lines": ["Built a REST API in Python for 3 teams"]}]},
            {"title": "Technical Skills", "entries": [
                {"heading": "", "right": "", "sub": "", "sub_right": "",
                 "lines": ["Languages: Python, SQL"]}]},
        ],
    }  # fmt: skip
    import json

    with SessionLocal() as db:
        db.execute(
            text("UPDATE tailored_resumes SET doc = CAST(:d AS JSONB)"), {"d": json.dumps(legacy)}
        )
        db.execute(
            text("UPDATE base_resumes SET doc = CAST(:d AS JSONB)"),
            {"d": json.dumps(legacy | {"skill_inventory": ["Python", "SQL"]})},
        )
        db.commit()

    for doc in (
        client.get(f"/resumes/{saved['id']}", headers=auth).json()["doc"],
        client.get("/resume/base", headers=auth).json(),
    ):
        experience, skills = (s["entries"][0] for s in doc["sections"])
        assert experience["lines"] == [] and experience["bullets"] == [
            "Built a REST API in Python for 3 teams"
        ]
        assert skills["lines"] == ["Languages: Python, SQL"] and skills["bullets"] == []

    import docx

    r = client.get(f"/resumes/{saved['id']}/download?format=docx", headers=auth)
    bullets = [
        p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs
        if p.style.name == "List Bullet"
    ]  # fmt: skip
    assert bullets == ["Built a REST API in Python for 3 teams"]


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #


def mixed_doc() -> dict:
    return {
        "name": "Ada Lovelace",
        "contact": ["ada@umd.edu", "College Park, MD"],
        "sections": [
            {"title": "Education", "entries": [
                {"heading": "University of Maryland", "right": "May 2028",
                 "sub": "B.S. Information Science", "sub_right": "College Park, MD",
                 "lines": ["Coursework: Databases, Statistics"],
                 "bullets": ["Dean's list, 4 semesters"]}]},
            {"title": "Technical Skills", "entries": [
                {"lines": ["**Languages:** Python, SQL", "Tools: Git/GitHub"]}]},
            {"title": "Projects", "entries": [
                {"heading": "Bus Delays", "right": "2025",
                 "bullets": ["Analyzed delays in Python and stored them with SQL on GitHub"]}]},
        ],
    }  # fmt: skip


def bold_words(pdf: bytes) -> tuple[str, list[str]]:
    """All text, and the text runs drawn in a bold font."""
    from pypdf import PdfReader

    page = PdfReader(io.BytesIO(pdf)).pages[0]
    bold: list[str] = []

    def visit(text, cm, tm, font, size):
        if font and "Bold" in str(font.get("/BaseFont", "")) and text.strip():
            bold.append(text.strip())

    return page.extract_text(visitor_text=visit), bold


def test_pdf_order_and_bolded_skills_in_bullets():
    rendered = resume_render.pdf(mixed_doc())
    assert rendered.pages == 1
    text, bold = bold_words(rendered.data)
    # Inside an entry: heading, sub, lines, then bullets.
    order = ["University of Maryland", "B.S. Information Science", "Coursework: Databases",
             "Dean's list", "TECHNICAL SKILLS", "PROJECTS", "Analyzed delays"]  # fmt: skip
    positions = [text.index(o) for o in order]
    assert positions == sorted(positions)
    # The skills named in the skills section are bold in the bullet; the
    # words around them are not.
    assert {"Python", "SQL", "GitHub"} <= set(bold)
    assert "Analyzed delays in" not in bold and "and stored them with" not in bold


def test_docx_same_content_order_and_bold_runs():
    import docx

    document = docx.Document(io.BytesIO(resume_render.docx(mixed_doc()).data))
    paragraphs = [p for p in document.paragraphs if p.text]
    assert [p.text for p in paragraphs] == [
        "Ada Lovelace",
        "ada@umd.edu  |  College Park, MD",
        "EDUCATION",
        "University of Maryland\tMay 2028",
        "B.S. Information Science\tCollege Park, MD",
        "Coursework: Databases, Statistics",
        "Dean's list, 4 semesters",
        "TECHNICAL SKILLS",
        "Languages: Python, SQL",
        "Tools: Git/GitHub",
        "PROJECTS",
        "Bus Delays\t2025",
        "Analyzed delays in Python and stored them with SQL on GitHub",
    ]
    styles = {p.text: p.style.name for p in paragraphs}
    assert styles["Dean's list, 4 semesters"] == "List Bullet"
    assert styles["Coursework: Databases, Statistics"] != "List Bullet"
    bullet = paragraphs[-1]
    assert [r.text for r in bullet.runs if r.bold] == ["Python", "SQL", "GitHub"]
    label = next(p for p in paragraphs if p.text.startswith("Languages"))
    assert [r.text for r in label.runs if r.bold] == ["Languages:"]


# --------------------------------------------------------------------------- #
# The honesty and lint rules, as v2 has them
# --------------------------------------------------------------------------- #


def v2_base() -> dict:
    return {
        "name": "Ada", "contact": [], "skill_inventory": ["Python", "SQL"],
        "sections": [
            {"title": "Experience", "entries": [
                {"heading": "Example Corp", "right": "2026", "sub": "", "sub_right": "",
                 "lines": [], "bullets": ["Built a REST API in Python for 3 teams"]}]},
            {"title": "Technical Skills", "entries": [
                {"heading": "Core", "right": "", "sub": "", "sub_right": "",
                 "lines": ["Languages: Python, SQL"], "bullets": []}]},
        ],
    }  # fmt: skip


def test_first_person_and_length_are_bullet_rules():
    base = v2_base()
    draft = {k: v for k, v in base.items() if k != "skill_inventory"}
    long = "Built a REST API in Python for 3 teams " * 7
    draft["sections"][0]["entries"][0]["lines"] = ["My role: backend", long.strip()]
    draft["sections"][0]["entries"][0]["bullets"] = ["I built a REST API in Python", long.strip()]
    cleaned, found = tailor.enforce(draft, base)
    entry = cleaned["sections"][0]["entries"][0]
    assert entry["lines"] == ["My role: backend", long.strip()]  # rows are not bullets
    assert entry["bullets"] == [long.strip()]
    assert sorted(v.rule for v in found) == ["length", "style"]


def test_skills_rows_are_checked_even_under_a_heading():
    base = v2_base()
    draft = {k: v for k, v in base.items() if k != "skill_inventory"}
    draft["sections"][1]["entries"][0]["lines"] = ["Languages: Python, SQL, Rust"]
    cleaned, found = tailor.enforce(draft, base)
    assert cleaned["sections"][1]["entries"][0]["lines"] == ["Languages: Python, SQL"]
    assert [v.detail for v in found] == ["'Rust' is not in the skill inventory"]


@pytest.mark.parametrize(
    "phrase", ["leveraged", "game-changer", "thrilled", "excited to", "hardworking", "go-getter"]
)
def test_the_v2_banned_list(phrase):
    base = v2_base()
    draft = {k: v for k, v in base.items() if k != "skill_inventory"}
    draft["sections"][0]["entries"][0]["bullets"] = [f"Built a REST API, {phrase} in Python"]
    cleaned, found = tailor.enforce(draft, base)
    assert cleaned["sections"][0]["entries"][0]["bullets"] == []
    assert [v.rule for v in found] == ["style"]


def test_the_prompt_asks_for_bullets_apart_from_lines():
    prompt = " ".join(tailor.TAILOR_SYSTEM.split())
    assert "bullet points in bullets, plain rows in lines" in prompt
    assert "Never add ** around skills yourself" in prompt
    assert "about 12 to 15 bullets" in prompt
    assert (
        "bullets"
        in tailor.TAILOR_SCHEMA["properties"]["draft"]["properties"]["sections"]["items"][
            "properties"
        ]["entries"]["items"]["required"]
    )


# --------------------------------------------------------------------------- #
# Previews
# --------------------------------------------------------------------------- #


def test_preview_a_saved_resume_inline(client, auth):
    saved = client.post("/resumes", json={"name": "Acme", "doc": resume_doc()}, headers=auth).json()
    r = client.get(f"/resumes/{saved['id']}/preview", headers=auth)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith('inline; filename="Acme.pdf"')
    assert r.headers["x-resume-pages"] == "1"
    other = register(client, email="other@example.com")
    gone = client.get(f"/resumes/{saved['id']}/preview", headers=other)
    assert (gone.status_code, gone.json()) == (404, {"detail": "That resume doesn't exist."})


def test_preview_a_draft(client, auth):
    r = client.post("/resume/preview", json={"doc": mixed_doc()}, headers=auth)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"] == 'inline; filename="preview.pdf"'
    assert r.headers["x-resume-pages"] == "1"
    assert (
        client.post("/resume/preview", json={"doc": {"name": ""}}, headers=auth).status_code == 422
    )
    assert client.post("/resume/preview", json={"doc": mixed_doc()}).status_code == 401


def test_draft_previews_are_rate_limited(client, auth, monkeypatch):
    limiter.reset()
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(config, "PREVIEW_RATE_LIMIT", "2/hour")
    try:
        for _ in range(2):
            assert (
                client.post("/resume/preview", json={"doc": resume_doc()}, headers=auth).status_code
                == 200
            )
        r = client.post("/resume/preview", json={"doc": resume_doc()}, headers=auth)
        assert r.status_code == 429
        assert r.json()["detail"].startswith("You've used previews a lot today.")
    finally:
        limiter.reset()


def test_cors_exposes_the_page_count(client, auth):
    r = client.post(
        "/resume/preview",
        json={"doc": resume_doc()},
        headers={**auth, "Origin": "http://localhost:3000"},
    )
    exposed = {h.strip().lower() for h in r.headers["access-control-expose-headers"].split(",")}
    assert {"x-resume-pages", "content-disposition", "retry-after"} <= exposed
