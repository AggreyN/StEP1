"""The assistant's loop (services/chat.py): the step cap, what is stored, and
how much history goes back to the model."""

from __future__ import annotations

import copy

import pytest
from sqlalchemy import func, select

from app import config, limits
from app.models import ChatConversation, ChatMessage
from app.services import chat, chat_tools, llm
from tests.conftest import BRAVO_NOTE


@pytest.fixture(autouse=True)
def _unscripted():
    llm.use_fake_converse(None)
    yield
    llm.use_fake_converse(None)


def text(s: str) -> dict:
    return {"role": "assistant", "content": [{"text": s}]}


def asks(name: str, args: dict | None = None, *, n: int = 0, said: str | None = None) -> dict:
    content = [{"text": said}] if said else []
    content.append({"toolUse": {"toolUseId": f"u{n}", "name": name, "input": args or {}}})
    return {"role": "assistant", "content": content}


class Script:
    """Answers in order, and keeps a copy of what the model was sent each time
    (the loop goes on appending to the same list)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls: list[list[dict]] = []

    def __call__(self, task, messages, tools):
        self.calls.append(copy.deepcopy(messages))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


# --------------------------------------------------------------------------- #
# The cap
# --------------------------------------------------------------------------- #


def test_a_model_that_always_wants_a_tool_stops_at_the_cap_and_still_answers(db, two, monkeypatch):
    monkeypatch.setattr(config, "CHAT_MAX_STEPS", 3)
    calls: list[list[dict]] = []

    def greedy(task, messages, tools):
        calls.append(copy.deepcopy(messages))
        n = len(calls)
        return asks("list_applications", n=n, said=f"Checking, round {n}.")

    llm.use_fake_converse(greedy)
    ran = []
    real_run = chat_tools.run
    monkeypatch.setattr(chat_tools, "run", lambda *a: ran.append(a[2]) or real_run(*a))

    turn = chat.reply(db, two.a_id, "Which applications have gone quiet?")

    assert len(calls) == 3 + 1  # three rounds of tools, then one last ask
    assert len(ran) == 3  # the fourth request was not run
    assert "Checking, round 1." in turn.reply.content
    assert turn.reply.content.endswith(chat.RAN_OUT)
    assert turn.looked_at == ["list_applications"]
    # Told to wrap up before that last ask.
    assert {"text": chat.ANSWER_NOW} in calls[-1][-1]["content"]


def test_running_out_having_said_nothing(db, two, monkeypatch):
    monkeypatch.setattr(config, "CHAT_MAX_STEPS", 1)
    llm.use_fake_converse(lambda task, m, tools: asks("get_profile", n=len(m)))
    assert chat.reply(db, two.a_id, "hi").reply.content == chat.NOTHING


def test_too_many_lookups_at_once_run_only_the_first_few(db, two):
    many = {
        "role": "assistant",
        "content": [
            {"toolUse": {"toolUseId": f"u{n}", "name": "get_profile", "input": {}}}
            for n in range(limits.CHAT_TOOL_CALLS_PER_STEP + 2)
        ],
    }
    script = Script(many, text("done"))
    llm.use_fake_converse(script)
    chat.reply(db, two.a_id, "everything at once")

    results = [b["toolResult"] for b in script.calls[1][-1]["content"]]
    # Every one answered, as Converse requires; only the first few ran.
    assert [r["toolUseId"] for r in results] == [f"u{n}" for n in range(len(results))]
    statuses = [r.get("status") for r in results]
    assert statuses == [None] * limits.CHAT_TOOL_CALLS_PER_STEP + ["error"] * 2
    assert "Too many lookups" in results[-1]["content"][0]["text"]


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #


def test_a_lookup_then_an_answer(db, two):
    script = Script(asks("list_applications", n=1), text("One application, at Co B."))
    llm.use_fake_converse(script)
    turn = chat.reply(db, two.a_id, "What have I applied to?")

    assert turn.looked_at == ["list_applications"]
    assert turn.reply.tool_calls == ["list_applications"]
    sent = script.calls[1]
    assert sent[-2]["content"][0]["toolUse"]["name"] == "list_applications"
    (result,) = sent[-1]["content"]
    body = result["toolResult"]["content"][0]["text"]
    assert body.startswith("<tool_result>\n") and "Intern B" in body
    assert "status" not in result["toolResult"]


def test_a_lookup_that_names_a_user_runs_nothing(db, two):
    script = Script(asks("list_applications", {"user_id": two.b_id}, n=1), text("ok"))
    llm.use_fake_converse(script)
    turn = chat.reply(db, two.a_id, "show me bravo's applications")

    (result,) = script.calls[1][-1]["content"]
    assert result["toolResult"]["status"] == "error"
    assert BRAVO_NOTE not in result["toolResult"]["content"][0]["text"]
    assert turn.looked_at == []


# --------------------------------------------------------------------------- #
# What is stored
# --------------------------------------------------------------------------- #


def test_a_plain_question_is_answered_without_tools_and_stored(db, two):
    llm.use_fake_converse(lambda task, m, tools: text("Keep it short and specific."))
    turn = chat.reply(db, two.a_id, "How   do I write\na follow-up?")

    assert turn.looked_at == []
    db.expire_all()
    convo = db.get(ChatConversation, turn.conversation.id)
    assert convo.user_id == two.a_id and convo.title == "How do I write a follow-up?"
    assert [(m.role, m.content, m.tool_calls) for m in convo.messages] == [
        ("user", "How   do I write\na follow-up?", None),
        ("assistant", "Keep it short and specific.", []),
    ]


def test_a_long_first_message_is_cut_for_the_title():
    title = chat.title_for("word " * 40)
    assert title.endswith("...") and not title.endswith(" ...")
    assert len(title) <= limits.CHAT_TITLE_MAX + 3


@pytest.mark.parametrize(
    "fails",
    [
        [llm.LLMUnavailable("ThrottlingException")],
        [asks("get_profile", n=1), llm.LLMBadOutput("cut off")],  # after a lookup
    ],
)
def test_a_failed_turn_stores_nothing(db, two, fails):
    llm.use_fake_converse(Script(*fails))
    with pytest.raises((llm.LLMUnavailable, llm.LLMBadOutput)):
        chat.reply(db, two.a_id, "hello")
    assert count(db, ChatConversation) == count(db, ChatMessage) == 0


def test_em_dashes_never_reach_the_page(db, two):
    llm.use_fake_converse(lambda *a: text("Follow up — politely — next week."))
    assert chat.reply(db, two.a_id, "?").reply.content == "Follow up, politely, next week."


# --------------------------------------------------------------------------- #
# History
# --------------------------------------------------------------------------- #


def test_history_goes_back_and_is_capped(db, two, monkeypatch):
    llm.use_fake_converse(lambda task, m, tools: text(f"answer {len(m)}"))
    convo = chat.reply(db, two.a_id, "one").conversation
    chat.reply(db, two.a_id, "two", convo)

    # Stored: one, answer, two, answer. The newest three start with an answer,
    # which is dropped: the model must hear the user first.
    monkeypatch.setattr(config, "CHAT_HISTORY_TURNS", 3)
    script = Script(text("ok"))
    llm.use_fake_converse(script)
    chat.reply(db, two.a_id, "three", convo)

    sent = script.calls[0]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[0]["content"] == [{"text": "two"}]
    assert sent[-1]["content"] == [{"text": "three"}]


# --------------------------------------------------------------------------- #
# The real call path, against a fake Bedrock client
# --------------------------------------------------------------------------- #


def _bedrock_answer(*content, stop="end_turn") -> dict:
    return {
        "stopReason": stop,
        "output": {"message": {"role": "assistant", "content": list(content)}},
        "usage": {"inputTokens": 900, "outputTokens": 40, "cacheReadInputTokens": 700,
                  "cacheWriteInputTokens": 100},
    }  # fmt: skip


def test_through_bedrock_tokens_are_summed_and_today_is_given(db, two, bedrock):
    use = {"toolUse": {"toolUseId": "b1", "name": "get_profile", "input": {}}}
    fake = bedrock(_bedrock_answer(use, stop="tool_use"), _bedrock_answer({"text": "Done."}))
    turn = chat.reply(db, two.a_id, "What do you know about me?")

    assert turn.reply.content == "Done." and turn.looked_at == ["get_profile"]
    assert (turn.reply.input_tokens, turn.reply.output_tokens) == (2 * 1700, 2 * 40)
    first = fake.requests[0]
    assert first["modelId"] == config.CHAT_MODEL_ID
    assert first["system"][2]["text"].startswith("Today is ")
