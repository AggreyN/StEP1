"""The weekly digest: who is due one, what it contains, and the unsubscribe
link that works with nobody signed in."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import config
from app.models import Application, MatchScore, Posting, Profile, SavedPosting
from app.services import digest, ses_email
from tests.conftest import make_row, onboard, register, seed

SENDER = "digest@step1careers.example"

# A Sunday, 18:30 in New York (EST, UTC-5).
SUNDAY = datetime(2026, 12, 20, 23, 30, tzinfo=UTC)


def _signed_up(client, db, *, opt_in: bool = True, email: str = "ada@umd.edu") -> int:
    """A fully onboarded user, opted into the digest. Returns the user id."""
    headers = register(client, email=email)
    onboard(client, headers)
    user_id = client.get("/me", headers=headers).json()["id"]
    profile = db.get(Profile, user_id)
    profile.weekly_digest_opt_in = opt_in
    db.commit()
    return user_id


def _posting_id(db, title: str) -> int:
    return db.execute(select(Posting.id).where(Posting.title == title)).scalar_one()


# --------------------------------------------------------------------------- #
# Deciding who is due
# --------------------------------------------------------------------------- #


def test_not_opted_in_is_never_due(client, db):
    _signed_up(client, db, opt_in=False)
    assert digest.due_profiles(db, SUNDAY) == []


def test_opted_in_and_never_sent_is_due(client, db):
    user_id = _signed_up(client, db)
    assert digest.due_profiles(db, SUNDAY) == [user_id]


def test_not_due_again_the_same_week(client, db):
    user_id = _signed_up(client, db)
    db.get(Profile, user_id).weekly_digest_sent_at = SUNDAY
    db.commit()
    assert digest.due_profiles(db, SUNDAY) == []


def test_due_again_the_next_sunday(client, db):
    user_id = _signed_up(client, db)
    # Last week's went out late, inside the catch-up window: still due.
    db.get(Profile, user_id).weekly_digest_sent_at = SUNDAY - timedelta(days=6, hours=6)
    db.commit()
    assert digest.due_profiles(db, SUNDAY) == [user_id]


def test_the_slot_is_sunday_evening_in_new_york_summer_and_winter():
    # 18:00 EST is 23:00 UTC; 18:00 EDT is 22:00 UTC.
    assert digest.latest_slot(SUNDAY) == datetime(2026, 12, 20, 23, 0, tzinfo=UTC)
    summer = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
    assert digest.latest_slot(summer) == datetime(2026, 7, 5, 22, 0, tzinfo=UTC)
    # Sunday afternoon: the slot is still last week's.
    early = SUNDAY - timedelta(hours=3)
    assert digest.latest_slot(early) == datetime(2026, 12, 13, 23, 0, tzinfo=UTC)


def test_sent_late_on_monday_but_never_midweek(client, db):
    user_id = _signed_up(client, db)
    assert digest.due_profiles(db, SUNDAY + timedelta(hours=20)) == [user_id]
    assert digest.due_profiles(db, SUNDAY + timedelta(days=3)) == []


def test_not_onboarded_is_never_due(client, db):
    headers = register(client)
    user_id = client.get("/me", headers=headers).json()["id"]
    db.add(Profile(user_id=user_id, weekly_digest_opt_in=True))
    db.commit()
    assert digest.due_profiles(db, SUNDAY) == []


# --------------------------------------------------------------------------- #
# Content
# --------------------------------------------------------------------------- #


def test_counts_only_this_weeks_activity(client, db):
    user_id = _signed_up(client, db)
    seed(
        [
            make_row("a", "Intern A", "Acme"),
            make_row("b", "Intern B", "Acme"),
            make_row("c", "Intern C", "Acme"),
        ]
    )
    a, b, c = (_posting_id(db, t) for t in ("Intern A", "Intern B", "Intern C"))
    now = datetime.now(UTC)
    db.add_all(
        [
            Application(user_id=user_id, posting_id=a, status="applied", applied_at=now),
            Application(
                user_id=user_id,
                posting_id=c,
                status="applied",
                applied_at=now - timedelta(days=30),
            ),
            SavedPosting(user_id=user_id, posting_id=b),
        ]
    )
    db.commit()
    since = now - digest.WEEK
    applied, saved = digest._weekly_counts(db, user_id, since)
    assert (applied, saved) == (1, 1)


def test_the_email_says_what_is_new_and_what_is_waiting(client, db, monkeypatch):
    seed([make_row(k, f"Software Engineer Intern {k}", "Acme") for k in "abc"])
    user_id = _signed_up(client, db)
    now = datetime.now(UTC)
    # b was listed before this week.
    db.get(Posting, _posting_id(db, "Software Engineer Intern b")).first_seen_at = now - timedelta(
        days=20
    )
    a = _posting_id(db, "Software Engineer Intern a")
    db.add(Application(user_id=user_id, posting_id=a, status="acknowledged", applied_at=now))
    db.commit()
    mail = {}
    monkeypatch.setattr(ses_email, "send", lambda **kw: mail.update(kw) or True)
    assert digest.send_one(db, user_id, now=now)
    assert mail["subject"] == "Your week on StEP1: 2 new matches, 1 waiting on a reply"
    assert "New matches this week: 2" in mail["text"]
    assert "Waiting on a reply: 1" in mail["text"]


def test_suggestions_exclude_applied_and_saved(client, db):
    user_id = _signed_up(client, db)
    seed(
        [
            make_row("a", "Applied Intern", "Acme"),
            make_row("b", "Saved Intern", "Acme"),
            make_row("c", "Open Intern", "Acme"),
        ]
    )
    applied_to, saved_one, open_match = (
        _posting_id(db, t) for t in ("Applied Intern", "Saved Intern", "Open Intern")
    )
    db.add_all(
        [
            Application(user_id=user_id, posting_id=applied_to, status="applied"),
            SavedPosting(user_id=user_id, posting_id=saved_one),
            MatchScore(
                user_id=user_id, posting_id=applied_to, score=90, reasons=[], profile_version=1
            ),
            MatchScore(
                user_id=user_id, posting_id=saved_one, score=85, reasons=[], profile_version=1
            ),
            MatchScore(
                user_id=user_id, posting_id=open_match, score=70, reasons=[], profile_version=1
            ),
        ]
    )
    db.commit()
    out = digest._suggestions(db, user_id, limit=5)
    assert [title for title, *_ in out] == ["Open Intern"]


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #


def test_sending_advances_the_ledger_even_when_nothing_is_configured_to_send(client, db):
    """SES_SENDER is empty in tests, same as production with the feature
    off: send_one still moves the ledger forward, so a dead sender does not
    retry the same person on every check forever."""
    user_id = _signed_up(client, db)
    assert config.SES_SENDER == ""
    now = datetime.now(UTC)
    sent = digest.send_one(db, user_id, now=now)
    assert sent is False
    db.expire_all()
    assert db.get(Profile, user_id).weekly_digest_sent_at == now


def test_send_due_sends_to_everyone_due_and_only_once(client, db, monkeypatch):
    sent_to = []

    class Fake:
        def send_email(self, **kw):
            sent_to.append(kw["Destination"]["ToAddresses"][0])
            return {}

    monkeypatch.setattr(ses_email, "_ses", lambda: Fake())
    monkeypatch.setattr(config, "SES_SENDER", SENDER)

    _signed_up(client, db)
    assert digest.send_due(SUNDAY) == 1
    assert digest.send_due(SUNDAY) == 0  # already sent; not due again inside the interval
    assert len(sent_to) == 1


def test_one_failure_does_not_stop_the_rest(client, db, monkeypatch):
    first = _signed_up(client, db, email="ada@umd.edu")
    second = _signed_up(client, db, email="grace@umd.edu")
    monkeypatch.setattr(config, "SES_SENDER", SENDER)

    calls = []

    def fake_send_one(db, user_id, *, now):
        calls.append(user_id)
        if user_id == first:
            raise RuntimeError("boom")
        db.get(Profile, user_id).weekly_digest_sent_at = now
        db.commit()
        return True

    monkeypatch.setattr(digest, "send_one", fake_send_one)
    digest.send_due(SUNDAY)
    assert set(calls) == {first, second}
    db.expire_all()
    assert db.get(Profile, second).weekly_digest_sent_at is not None
    assert db.get(Profile, first).weekly_digest_sent_at is None


# --------------------------------------------------------------------------- #
# Unsubscribe link
# --------------------------------------------------------------------------- #


def test_unsubscribe_token_names_the_right_user(monkeypatch):
    monkeypatch.setattr(config, "DIGEST_UNSUBSCRIBE_SECRET", "k" * 48)
    token = ses_email.unsubscribe_token(42)
    assert ses_email.verify_unsubscribe_token(token) == 42


def test_unsubscribe_token_rejects_tampering(monkeypatch):
    monkeypatch.setattr(config, "DIGEST_UNSUBSCRIBE_SECRET", "k" * 48)
    token = ses_email.unsubscribe_token(42)
    forged = token.replace("42", "43", 1)
    assert ses_email.verify_unsubscribe_token(forged) is None
    assert ses_email.verify_unsubscribe_token("not-a-token") is None


def test_unsubscribe_route_turns_off_the_flag(client, db, monkeypatch):
    monkeypatch.setattr(config, "DIGEST_UNSUBSCRIBE_SECRET", "k" * 48)
    user_id = _signed_up(client, db)
    token = ses_email.unsubscribe_token(user_id)

    r = client.get(f"/unsubscribe/digest?token={token}")
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Profile, user_id).weekly_digest_opt_in is False


def test_unsubscribe_route_rejects_a_bad_token(client, monkeypatch):
    monkeypatch.setattr(config, "DIGEST_UNSUBSCRIBE_SECRET", "k" * 48)
    r = client.get("/unsubscribe/digest?token=garbage")
    assert r.status_code == 400


# --------------------------------------------------------------------------- #
# Account settings
# --------------------------------------------------------------------------- #


def test_toggle_opt_in_from_account_settings(client):
    headers = register(client)
    onboard(client, headers)

    assert client.get("/profile/digest", headers=headers).json() == {"opt_in": False}

    r = client.patch("/profile/digest", json={"opt_in": True}, headers=headers)
    assert r.status_code == 200
    assert r.json() == {"opt_in": True}

    assert client.get("/profile/digest", headers=headers).json() == {"opt_in": True}
