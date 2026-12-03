"""The assistant's per-person daily allowance: a 429 with Retry-After, one
person's use never counts against another's, and a refusal costs nothing."""

from __future__ import annotations

import pytest

from app import config
from app.ratelimit import limiter
from app.services import llm

ASK = {"message": "How do I write a follow-up?"}


@pytest.fixture()
def limited(monkeypatch):
    limiter.reset()
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(config, "CHAT_RATE_LIMIT", "2/day")
    yield
    limiter.reset()


@pytest.fixture()
def calls():
    """How many times the model was asked."""
    asked = []

    def model(task, messages, tools):
        asked.append(task)
        return {"role": "assistant", "content": [{"text": "Short and specific."}]}

    llm.use_fake_converse(model)
    yield asked
    llm.use_fake_converse(None)


def test_past_the_allowance_is_a_429_with_retry_after(client, two, limited, calls):
    for _ in range(2):
        assert client.post("/chat", json=ASK, headers=two.a).status_code == 200
    r = client.post("/chat", json=ASK, headers=two.a)

    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert r.json()["detail"].startswith("You've used the assistant a lot today. Try again")
    assert len(calls) == 2  # the refusal never reached the model
    assert len(client.get("/chat/conversations", headers=two.a).json()["items"]) == 2


def test_one_persons_use_does_not_count_against_anothers(client, two, limited, calls):
    for _ in range(2):
        client.post("/chat", json=ASK, headers=two.a)
    assert client.post("/chat", json=ASK, headers=two.a).status_code == 429
    assert client.post("/chat", json=ASK, headers=two.b).status_code == 200


def test_a_404_spends_nothing(client, two, limited, calls):
    """Asking about someone else's conversation is refused before the
    allowance is counted, so probing for ids does not use it up (nor reveal,
    by a 429, that one exists)."""
    theirs = client.post("/chat", json=ASK, headers=two.a).json()["conversation_id"]
    for _ in range(3):
        r = client.post("/chat", json=ASK | {"conversation_id": theirs}, headers=two.b)
        assert r.status_code == 404
    assert client.post("/chat", json=ASK, headers=two.b).status_code == 200
