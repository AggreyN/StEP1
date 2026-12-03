"""The assistant's loop: a student's message in, one answer out, looking
things up with the read-only tools in services/chat_tools.py on the way.

    1. the last CHAT_HISTORY_TURNS messages of the conversation
    2. the new message
    3. llm.converse()
    4. the model asked for tools: run them, add the results, go to 3
       it did not: that is the answer
    5. after CHAT_MAX_STEPS rounds of tools the model is told to answer with
       what it has, and asked once more. Whatever comes back is final: a tool
       it still asks for is not run, and the reply says it ran out.

The cap is not optional. A model that keeps searching with slightly different
arguments is how one cent becomes a dollar. Converse cannot be called without
the tool list once tool blocks are in the conversation, so the cap is enforced
here, by not running them, rather than by hiding the tools.

Nothing is stored until there is an answer. A turn the model fails on
(LLMUnavailable, LLMBadOutput) leaves the conversation as it was, which also
keeps its history alternating user, assistant, as Converse requires.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import config, limits
from app.models import ChatConversation, ChatMessage
from app.services import chat_tools, llm
from app.services.chat_prompt import SYSTEM

RAN_OUT = (
    "(I ran out of lookups for this question, so this answer may be incomplete. "
    "A narrower question will go further.)"
)
NOTHING = (
    "I looked through your data but ran out of lookups before I could answer. "
    "Try a narrower question."
)
EMPTY = "Sorry, I don't have an answer to that. Could you ask it another way?"
ANSWER_NOW = (
    "You have used all your lookups for this question. Answer now with what you "
    "have, without calling a tool."
)
TOO_MANY = f"Too many lookups at once: ask for at most {limits.CHAT_TOOL_CALLS_PER_STEP}."
_EM_DASH = re.compile(r"\s*—\s*")


@dataclass
class Turn:
    conversation: ChatConversation
    reply: ChatMessage
    looked_at: list[str]


def owned(db: Session, conversation_id: int, user_id: int) -> ChatConversation | None:
    """The caller's conversation, or None: someone else's and one that never
    existed look the same."""
    return db.scalar(
        select(ChatConversation).where(
            ChatConversation.id == conversation_id, ChatConversation.user_id == user_id
        )
    )


def drop_stale(db: Session, now: datetime | None = None) -> int:
    """Delete every conversation nobody has written in for CHAT_RETENTION_DAYS,
    its messages with it (ON DELETE CASCADE). Returns how many went. Chat
    holds more about a person than anything else here; keep less of it."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=config.CHAT_RETENTION_DAYS)
    gone = db.execute(
        delete(ChatConversation).where(ChatConversation.last_message_at < cutoff)
    ).rowcount
    db.commit()
    return gone


def title_for(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limits.CHAT_TITLE_MAX:
        return flat
    return flat[: limits.CHAT_TITLE_MAX].rstrip() + "..."


def _history(db: Session, conversation: ChatConversation | None) -> list[dict]:
    if conversation is None:
        return []
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(config.CHAT_HISTORY_TURNS)
    ).all()
    messages = [{"role": m.role, "content": [{"text": m.content}]} for m in reversed(rows)]
    # A cut that lands between a question and its answer leaves the answer
    # first; Converse wants the user to speak first.
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def _run_tools(db: Session, user_id: int, uses: list[dict], looked_at: list[str]) -> list[dict]:
    """A toolResult for every toolUse, as Converse requires. Past the per-step
    limit the result is an error and nothing runs."""
    results = []
    for n, use in enumerate(uses):
        if n < limits.CHAT_TOOL_CALLS_PER_STEP:
            text, ok = chat_tools.run(db, user_id, use.get("name", ""), use.get("input"))
        else:
            text, ok = chat_tools.fence({"error": TOO_MANY}), False
        if ok and use["name"] not in looked_at:
            looked_at.append(use["name"])
        block = {"toolUseId": use["toolUseId"], "content": [{"text": text}]}
        if not ok:
            block["status"] = "error"
        results.append({"toolResult": block})
    return results


def reply(
    db: Session, user_id: int, text: str, conversation: ChatConversation | None = None
) -> Turn:
    """Answer `text` in `conversation` (the caller's own, already checked; None
    starts one), store both messages, and return the stored reply."""
    messages = _history(db, conversation) + [{"role": "user", "content": [{"text": text}]}]
    context = f"Today is {datetime.now(UTC):%A, %B %d, %Y}."
    specs = chat_tools.specs()
    looked_at: list[str] = []
    said: list[str] = []  # text the model wrote alongside its tool calls
    tokens_in = tokens_out = 0
    answer: str | None = None

    for step in range(config.CHAT_MAX_STEPS + 1):
        message, usage = llm.converse(
            task="chat",
            system=SYSTEM,
            context=context,
            messages=messages,
            tools=specs,
            max_tokens=config.CHAT_MAX_TOKENS,
        )
        # Every prompt token, cached or not; the per-call log has the split.
        tokens_in += usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
        tokens_out += usage.output_tokens
        texts = [b["text"] for b in message["content"] if b.get("text")]
        uses = [b["toolUse"] for b in message["content"] if "toolUse" in b]
        if not uses:
            answer = "\n\n".join(texts)
            break
        said += texts
        if step == config.CHAT_MAX_STEPS:
            break  # the last call still asked for a tool: it is not run
        messages.append(message)
        results = _run_tools(db, user_id, uses, looked_at)
        if step == config.CHAT_MAX_STEPS - 1:
            results.append({"text": ANSWER_NOW})
        messages.append({"role": "user", "content": results})

    if answer is None:
        answer = "\n\n".join([*said, RAN_OUT]) if said else NOTHING
    # The rest of the product's copy has none; the assistant is the only part
    # that writes prose at runtime, so it is held to that here, not just asked.
    answer = _EM_DASH.sub(", ", answer).strip() or EMPTY

    if conversation is None:
        conversation = ChatConversation(user_id=user_id, title=title_for(text))
        db.add(conversation)
        db.flush()
    db.add(ChatMessage(conversation_id=conversation.id, role="user", content=text))
    stored = ChatMessage(
        conversation_id=conversation.id,
        role="assistant",
        content=answer,
        tool_calls=looked_at,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
    )
    db.add(stored)
    conversation.last_message_at = datetime.now(UTC)
    db.commit()
    return Turn(conversation=conversation, reply=stored, looked_at=looked_at)
