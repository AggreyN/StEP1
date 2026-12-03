"""The one place that calls a language model.

LLM_BACKEND chooses:

  * bedrock: Claude on Amazon Bedrock, through bedrock-runtime's Converse
    API. TAILOR_MODEL_ID and CHAT_MODEL_ID name the inference profiles.
  * fake: no model at all. Deterministic answers built from the input, for
    the tests and for working on the app without AWS. Tests can swap in
    their own answer with `use_fake(fn)` / `use_fake_converse(fn)`.

Two entry points, each doing one thing:

  * call_tool: one forced tool call whose input is the JSON the caller wants,
    with a JSON schema for it: structured output. What comes back is still
    checked by the caller (services/tailor.py), because a schema says what
    shape the answer has, not whether it is true.
  * converse: one turn of a conversation in which the model may call tools
    or answer, as it chooses. The caller (services/chat.py) runs the loop.

Timeouts are short and bounded, a throttled call is retried once after a
short pause, and anything else that goes wrong at Bedrock is LLMUnavailable,
which the routes turn into a 503. Token usage is logged for every call; the
prompts and answers, which hold a person's resume, never are.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass

from app import config

log = logging.getLogger(__name__)

# Bedrock error codes that mean "not now", worth one more try.
_RETRY = {"ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException"}
_RETRY_PAUSE_S = 2.0


class LLMUnavailable(Exception):
    """The model could not be reached or refused for a reason that is not the
    caller's fault. The message is for the log, never the response."""


class LLMBadOutput(Exception):
    """The model answered, but not with the tool call it was asked for."""


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: int = 0


# --------------------------------------------------------------------------- #
# Fake
# --------------------------------------------------------------------------- #

FakeFn = Callable[[str, str], dict]
_fake: FakeFn | None = None


def use_fake(fn: FakeFn | None) -> None:
    """Tests: answer every fake call with fn(task, user_message)."""
    global _fake
    _fake = fn


def _call_fake(task: str, user: str) -> tuple[dict, Usage]:
    if _fake is not None:
        return _fake(task, user), Usage(model="fake")
    from app.services import tailor

    return tailor.fake_answer(task, user), Usage(model="fake")


# fn(task, messages, tools) -> the assistant message, in Converse's shape.
FakeConverseFn = Callable[[str, list[dict], list[dict]], dict]
_fake_converse: FakeConverseFn | None = None

_FAKE_REPLY = "Chat is not connected here, so this is a stand-in reply."


def use_fake_converse(fn: FakeConverseFn | None) -> None:
    """Tests: answer every fake converse() with fn(task, messages, tools)."""
    global _fake_converse
    _fake_converse = fn


def _default_fake_converse(messages: list[dict], tools: list[dict]) -> dict:
    """Enough of a model to drive the loop end to end with no AWS: asked about
    applications, it looks them up once, then answers. Nothing else is real."""
    last = messages[-1]["content"]
    results = [b["toolResult"] for b in last if "toolResult" in b]
    if results:
        text = f"{_FAKE_REPLY} It looked at {len(results)} result(s)."
        return {"role": "assistant", "content": [{"text": text}]}
    asked = " ".join(b.get("text", "") for b in last).lower()
    if "application" in asked and any(t["name"] == "list_applications" for t in tools):
        call = {"toolUseId": f"fake-{len(messages)}", "name": "list_applications", "input": {}}
        return {"role": "assistant", "content": [{"toolUse": call}]}
    return {"role": "assistant", "content": [{"text": _FAKE_REPLY}]}


def _converse_fake(task: str, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage]:
    if _fake_converse is not None:
        return _fake_converse(task, messages, tools), Usage(model="fake")
    return _default_fake_converse(messages, tools), Usage(model="fake")


# --------------------------------------------------------------------------- #
# Bedrock
# --------------------------------------------------------------------------- #


def _bedrock():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "bedrock-runtime",
        region_name=config.AWS_REGION,
        config=Config(
            connect_timeout=5,
            read_timeout=config.LLM_TIMEOUT_S,
            # One attempt here; the one retry is ours, below, so it is counted.
            retries={"max_attempts": 1, "mode": "standard"},
        ),
    )


def _send(task: str, request: dict) -> tuple[dict, int]:
    """One Converse request, retried once if Bedrock says "not now". Returns
    the response and the final attempt's latency in ms."""
    from botocore.exceptions import BotoCoreError, ClientError

    client = _bedrock()
    for attempt in (1, 2):
        started = time.perf_counter()
        try:
            # By name, not **request: nothing in a service unpacks a mapping
            # into a call (tests/test_field_tampering.py).
            response = client.converse(
                modelId=request["modelId"],
                system=request["system"],
                messages=request["messages"],
                inferenceConfig=request["inferenceConfig"],
                toolConfig=request["toolConfig"],
            )
            break
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "ClientError")
            if code in _RETRY and attempt == 1:
                log.warning("llm: %s, retrying once", code, extra={"task": task})
                time.sleep(_RETRY_PAUSE_S)
                continue
            raise LLMUnavailable(code) from None
        except BotoCoreError as exc:
            raise LLMUnavailable(type(exc).__name__) from None
    return response, round((time.perf_counter() - started) * 1000)


def _usage(response: dict, model: str, latency_ms: int) -> Usage:
    raw = response.get("usage", {})
    return Usage(
        model=model,
        input_tokens=raw.get("inputTokens", 0),
        output_tokens=raw.get("outputTokens", 0),
        cache_read_tokens=raw.get("cacheReadInputTokens", 0),
        cache_write_tokens=raw.get("cacheWriteInputTokens", 0),
        latency_ms=latency_ms,
    )


def _call_bedrock(
    *, task: str, system: str, user: str, tool: str, description: str, schema: dict, max_tokens: int
) -> tuple[dict, Usage]:
    request = {
        "modelId": config.TAILOR_MODEL_ID,
        # The instructions are the same for every call of a task: cached
        # once long enough to be (below the model's minimum it is a no-op).
        "system": [{"text": system}, {"cachePoint": {"type": "default"}}],
        "messages": [{"role": "user", "content": [{"text": user}]}],
        "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0.2},
        "toolConfig": {
            "tools": [
                {
                    "toolSpec": {
                        "name": tool,
                        "description": description,
                        "inputSchema": {"json": schema},
                    }
                }
            ],
            "toolChoice": {"tool": {"name": tool}},
        },
    }
    response, latency_ms = _send(task, request)
    usage = _usage(response, config.TAILOR_MODEL_ID, latency_ms)
    if response.get("stopReason") == "max_tokens":
        raise LLMBadOutput("the answer was cut off at max_tokens")
    for block in response.get("output", {}).get("message", {}).get("content", []):
        call = block.get("toolUse")
        if call and call.get("name") == tool and isinstance(call.get("input"), dict):
            return call["input"], usage
    raise LLMBadOutput(f"no {tool} call in the answer (stop: {response.get('stopReason')})")


def _converse_bedrock(
    *,
    task: str,
    system: str,
    context: str | None,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
) -> tuple[dict, Usage]:
    system_blocks = [{"text": system}, {"cachePoint": {"type": "default"}}]
    if context:
        # After the cache point, so what changes daily never moves the prefix.
        system_blocks.append({"text": context})
    request = {
        "modelId": config.CHAT_MODEL_ID,
        "system": system_blocks,
        "messages": messages,
        "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0.3},
        "toolConfig": {
            "tools": [{"toolSpec": spec} for spec in tools],
            "toolChoice": {"auto": {}},
        },
    }
    response, latency_ms = _send(task, request)
    usage = _usage(response, config.CHAT_MODEL_ID, latency_ms)
    message = response.get("output", {}).get("message") or {}
    content = message.get("content") or []
    if not content:
        raise LLMBadOutput(f"an empty answer (stop: {response.get('stopReason')})")
    # A tool call cut off mid-arguments cannot be trusted. Cut-off prose is
    # still most of an answer, and is kept.
    if response.get("stopReason") == "max_tokens" and any("toolUse" in b for b in content):
        raise LLMBadOutput("a tool call was cut off at max_tokens")
    return {"role": "assistant", "content": content}, usage


# --------------------------------------------------------------------------- #
# The one entry point
# --------------------------------------------------------------------------- #


def call_tool(
    *,
    task: str,
    system: str,
    user: str,
    tool: str,
    description: str,
    schema: dict,
    max_tokens: int | None = None,
) -> tuple[dict, Usage]:
    """Ask the model for one `tool` call matching `schema`; return its input."""
    if config.LLM_BACKEND == "fake":
        answer, usage = _call_fake(task, user)
    else:
        answer, usage = _call_bedrock(
            task=task,
            system=system,
            user=user,
            tool=tool,
            description=description,
            schema=schema,
            max_tokens=max_tokens or config.LLM_MAX_TOKENS,
        )
    # Counts and timings only. Never the prompt or the answer.
    log.info("llm call", extra={"task": task} | asdict(usage))
    return answer, usage


def converse(
    *,
    task: str,
    system: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
    context: str | None = None,
) -> tuple[dict, Usage]:
    """One turn of a conversation, with tools the model may choose to call
    (toolChoice auto). `messages` is the conversation so far in Converse's
    shape, prior toolUse and toolResult blocks included; `tools` are toolSpec
    dicts. `system` is cached; `context` (today's date, say) goes after the
    cache point. Returns the assistant's message and the usage. Runs no tool
    and loops on nothing: the caller runs the loop."""
    if config.LLM_BACKEND == "fake":
        message, usage = _converse_fake(task, messages, tools)
    else:
        message, usage = _converse_bedrock(
            task=task,
            system=system,
            context=context,
            messages=messages,
            tools=tools,
            max_tokens=max_tokens,
        )
    # Counts and timings only. Never the conversation: it is about a person.
    log.info("llm call", extra={"task": task} | asdict(usage))
    return message, usage
