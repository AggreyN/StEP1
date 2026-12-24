"""The ghost notice: who hears about it, once, and what it says."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app import config
from app.models import Application, Profile
from app.services import ses_email
from app.services.ghost_notice import ghost_and_notify
from tests.conftest import make_row, onboard, register, seed

NOW = datetime(2026, 12, 20, tzinfo=UTC)


@pytest.fixture()
def mail(monkeypatch):
    sent = []
    monkeypatch.setattr(config, "SES_SENDER", "digest@step1careers.example")
    monkeypatch.setattr(config, "DIGEST_UNSUBSCRIBE_SECRET", "k" * 48)
    monkeypatch.setattr(ses_email, "send", lambda **kw: sent.append(kw) or True)
    return sent


def _applied(client, db, email: str, keys: str, *, opt_in: bool = True) -> None:
    headers = register(client, email=email)
    onboard(client, headers)
    for key in keys:
        r = client.post(
            "/applications",
            json={"posting_id": f"simplify:{key}", "applied_at": "2026-09-01T12:00:00Z"},
            headers=headers,
        )
        assert r.status_code == 201, r.text
    user_id = client.get("/me", headers=headers).json()["id"]
    db.get(Profile, user_id).weekly_digest_opt_in = opt_in
    db.commit()


def test_one_email_per_person_with_only_their_own(client, db, mail):
    seed([make_row(k, f"Intern {k.upper()}", f"Co {k.upper()}") for k in "abc"])
    _applied(client, db, "ada@umd.edu", "ab")
    _applied(client, db, "grace@umd.edu", "c")

    assert ghost_and_notify(db, NOW) == 3
    ada, grace = sorted(mail, key=lambda m: m["to"])
    assert ada["subject"] == "2 applications closed after 30 days with no reply"
    assert grace["subject"] == "Co C: closed after 30 days with no reply"
    assert "Intern A at Co A" in ada["text"] and "Intern B at Co B" in ada["text"]
    assert "Co C" not in ada["text"] + ada["html"]
    assert "Nothing you did." in grace["text"] and "Nothing you did." in grace["html"]

    # The next night there is nothing new to say.
    assert ghost_and_notify(db, NOW) == 0
    assert len(mail) == 2


def test_no_email_without_opting_in_but_still_ghosted(client, db, mail):
    seed([make_row("a", "Intern A", "Co A")])
    _applied(client, db, "ada@umd.edu", "a", opt_in=False)
    assert ghost_and_notify(db, NOW) == 1
    assert mail == []
    assert db.scalars(select(Application.status)).all() == ["ghosted"]


def test_a_failed_email_does_not_undo_the_ghosting(client, db, mail, monkeypatch):
    seed([make_row("a", "Intern A", "Co A")])
    _applied(client, db, "ada@umd.edu", "a")

    def boom(**_):
        raise RuntimeError("boom")

    monkeypatch.setattr(ses_email, "send", boom)
    assert ghost_and_notify(db, NOW) == 1
    db.expire_all()
    assert db.scalars(select(Application.status)).all() == ["ghosted"]


def test_names_from_the_lists_are_escaped(client, db, mail):
    seed([make_row("a", "Intern <b>A</b>", "R&D <script>")])
    _applied(client, db, "ada@umd.edu", "a")
    ghost_and_notify(db, NOW)
    assert "<script>" not in mail[0]["html"]
    assert "R&amp;D &lt;script&gt;" in mail[0]["html"]
