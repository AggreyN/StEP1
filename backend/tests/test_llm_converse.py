"""llm.converse(): the multi-turn call the in-app assistant runs its loop on.

No test here reaches a model. The Bedrock path runs against a fake boto3
client (conftest.bedrock); the fake backend is tested as itself, since it is
what the app runs on with no AWS account.
"""

from __future__ import annotations

import logging

import pytest
from botocore.exceptions import ReadTimeoutError

from app import config
from app.services import llm
from tests.conftest import throttled

TOOLS = [
    {
        "name": "list_applications",
        "description": "The user's applications.",
        "inputSchema": {"json": {"type": "object", "properties": {}}},
    }
]


def said(text: str) -> dict:
    return {"role": "user", "content": [{"text": text}]}


def reply(*content, stop: str = "end_turn") -> dict:
    return {
        "stopReason": stop,
        "output": {"message": {"role": "assistant", "content": list(content)}},
        "usage": {"inputTokens": 900, "outputTokens": 40, "cacheReadInputTokens": 700,
                  "cacheWriteInputTokens": 0},
    }  # fmt: skip


def call(messages=None, **over):
    kw = {
        "task": "chat",
        "system": "RULES",
        "messages": messages or [said("PRIVATE QUESTION")],
        "tools": TOOLS,
        "max_tokens": 321,
    }
    return llm.converse(**(kw | over))


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(llm.log, "disabled", False)
    llm.use_fake_converse(None)
    yield
    llm.use_fake_converse(None)


# --------------------------------------------------------------------------- #
# Bedrock
# --------------------------------------------------------------------------- #


def test_request_shape_and_usage_logged(bedrock, caplog, monkeypatch):
    # Distinct from TAILOR_MODEL_ID, whose default is the same string: this
    # proves chat asks for its own setting, not tailoring's.
    monkeypatch.setattr(config, "CHAT_MODEL_ID", "test-chat-model")
    history = [
        said("Which applications have gone quiet?"),
        {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t1",
                                                       "name": "list_applications", "input": {}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "t1",
                                                     "content": [{"text": "[]"}]}}]},
    ]  # fmt: skip
    fake = bedrock(reply({"text": "None have."}))
    with caplog.at_level(logging.INFO, logger="app.services.llm"):
        message, usage = call(history)

    assert message == {"role": "assistant", "content": [{"text": "None have."}]}
    assert usage.model == "test-chat-model"
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (900, 40, 700)
    (request,) = fake.requests
    assert request["modelId"] == "test-chat-model"
    # The model decides whether to look anything up.
    assert request["toolConfig"]["toolChoice"] == {"auto": {}}
    assert request["toolConfig"]["tools"] == [{"toolSpec": TOOLS[0]}]
    # Same long system prompt every call: the one place caching pays.
    assert request["system"] == [{"text": "RULES"}, {"cachePoint": {"type": "default"}}]
    # The real conversation, prior tool blocks and all.
    assert request["messages"] == history
    assert request["inferenceConfig"]["maxTokens"] == 321

    record = next(r for r in caplog.records if r.getMessage() == "llm call")
    assert record.task == "chat" and record.input_tokens == 900
    for secret in ("RULES", "gone quiet", "None have"):
        assert secret not in caplog.text


def test_context_goes_after_the_cache_point(bedrock):
    fake = bedrock(reply({"text": "ok"}))
    call(context="Today is 2026-12-02.")
    assert fake.requests[0]["system"] == [
        {"text": "RULES"},
        {"cachePoint": {"type": "default"}},
        {"text": "Today is 2026-12-02."},
    ]


def test_a_tool_call_comes_back_as_the_model_wrote_it(bedrock):
    use = {"toolUse": {"toolUseId": "t9", "name": "list_applications", "input": {"x": 1}}}
    bedrock(reply(use, stop="tool_use"))
    assert call()[0]["content"] == [use]


def test_throttling_is_retried_once(bedrock):
    fake = bedrock(throttled(), reply({"text": "ok"}))
    assert call()[0]["content"] == [{"text": "ok"}]
    assert len(fake.requests) == 2


@pytest.mark.parametrize(
    "outcomes",
    [
        (throttled(), throttled()),
        (throttled("AccessDeniedException"),),
        (throttled("ValidationException"),),
        (ReadTimeoutError(endpoint_url="https://bedrock"),),
    ],
)
def test_unavailable(bedrock, outcomes):
    bedrock(*outcomes)
    with pytest.raises(llm.LLMUnavailable):
        call()


def test_a_cut_off_tool_call_is_bad_output_but_cut_off_text_is_kept(bedrock):
    """A tool call cut off mid-arguments cannot be trusted. A reply cut off
    mid-sentence is still most of an answer, and better than none."""
    use = {"toolUse": {"toolUseId": "t", "name": "list_applications", "input": {}}}
    bedrock(reply(use, stop="max_tokens"))
    with pytest.raises(llm.LLMBadOutput):
        call()
    bedrock(reply({"text": "A long answer that ran o"}, stop="max_tokens"))
    assert call()[0]["content"] == [{"text": "A long answer that ran o"}]


def test_an_empty_answer_is_bad_output(bedrock):
    bedrock({"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": []}}})
    with pytest.raises(llm.LLMBadOutput):
        call()


# --------------------------------------------------------------------------- #
# The fake backend
# --------------------------------------------------------------------------- #


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(config, "LLM_BACKEND", "fake")


def test_a_scripted_fake_sees_the_conversation(fake):
    seen = []

    def script(task, messages, tools):
        seen.append((task, messages, [t["name"] for t in tools]))
        return {"role": "assistant", "content": [{"text": "scripted"}]}

    llm.use_fake_converse(script)
    message, usage = call()
    assert message["content"] == [{"text": "scripted"}] and usage.model == "fake"
    assert seen == [("chat", [said("PRIVATE QUESTION")], ["list_applications"])]


def test_the_default_fake_looks_applications_up_then_answers(fake):
    asked = said("Which applications have gone quiet?")
    first, _ = call([asked])
    (block,) = first["content"]
    assert block["toolUse"]["name"] == "list_applications"
    assert block["toolUse"]["input"] == {}

    result = {"toolResult": {"toolUseId": block["toolUse"]["toolUseId"],
                             "content": [{"text": "[]"}]}}  # fmt: skip
    second, _ = call([asked, first, {"role": "user", "content": [result]}])
    (answer,) = second["content"]
    assert list(answer) == ["text"] and answer["text"]


def test_the_default_fake_answers_a_plain_question_without_tools(fake):
    (answer,) = call([said("How do I write a follow-up?")])[0]["content"]
    assert list(answer) == ["text"]
    assert "—" not in answer["text"]  # no em dashes, here too


def test_the_default_fake_only_asks_for_a_tool_it_was_given(fake):
    (answer,) = call([said("my applications")], tools=[])[0]["content"]
    assert list(answer) == ["text"]
