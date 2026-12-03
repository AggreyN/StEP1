"""The in-app assistant.

    POST   /chat                         a message in, the assistant's answer out
    GET    /chat/conversations           the caller's conversations, newest first
    GET    /chat/conversations/{id}      one, with its messages
    DELETE /chat/conversations/{id}

Everything is the caller's own: another person's conversation is a 404, the
same 404 as one that does not exist, whether reading, continuing or deleting
it. The loop and its tools are in services/chat.py and services/chat_tools.py;
nothing the assistant does can write anything but its own conversation.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, limits
from app.deps import current_user, get_db
from app.models import ChatConversation, ChatMessage, User
from app.ratelimit import take, used_a_lot
from app.schemas import (
    ChatConversationDetailOut,
    ChatConversationListOut,
    ChatConversationOut,
    ChatIn,
    ChatMessageOut,
    ChatOut,
)
from app.services import chat, llm

router = APIRouter(tags=["chat"])
log = logging.getLogger(__name__)

NOT_THERE = "That conversation doesn't exist."
BUSY = "The assistant is busy right now. Try again in a minute."


def _owned(db: Session, conversation_id: int, user_id: int) -> ChatConversation:
    conversation = chat.owned(db, conversation_id, user_id)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_THERE)
    return conversation


def _message(m: ChatMessage) -> ChatMessageOut:
    return ChatMessageOut(
        role=m.role, content=m.content, created_at=m.created_at, looked_at=m.tool_calls or []
    )


def _conversation(c: ChatConversation) -> ChatConversationOut:
    return ChatConversationOut(
        id=c.id, title=c.title, created_at=c.created_at, last_message_at=c.last_message_at
    )


@router.post("/chat", response_model=ChatOut)
def post_chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    conversation = None
    if body.conversation_id is not None:
        conversation = _owned(db, body.conversation_id, user.id)
    # Per person, not per address: it bounds a runaway loop, not normal use.
    wait = take(config.CHAT_RATE_LIMIT, ("chat", str(user.id)))
    if wait is not None:
        return used_a_lot("the assistant", wait)
    try:
        turn = chat.reply(db, user.id, body.message, conversation)
    except (llm.LLMUnavailable, llm.LLMBadOutput) as exc:
        db.rollback()
        log.error("chat failed", extra={"user_id": user.id, "error": str(exc)[:200]})
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, BUSY, headers={"Retry-After": "60"}
        ) from None
    return ChatOut(
        conversation_id=turn.conversation.id,
        message=_message(turn.reply),
        looked_at=turn.looked_at,
    )


@router.get("/chat/conversations", response_model=ChatConversationListOut)
def list_conversations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ChatConversation)
        .where(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.last_message_at.desc(), ChatConversation.id.desc())
        .limit(limits.CHAT_CONVERSATIONS_LISTED)
    )
    return ChatConversationListOut(items=[_conversation(c) for c in rows])


@router.get("/chat/conversations/{conversation_id}", response_model=ChatConversationDetailOut)
def get_conversation(
    conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    c = _owned(db, conversation_id, user.id)
    return ChatConversationDetailOut(
        id=c.id,
        title=c.title,
        created_at=c.created_at,
        last_message_at=c.last_message_at,
        messages=[_message(m) for m in c.messages],
    )


@router.delete(
    "/chat/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_conversation(
    conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    db.delete(_owned(db, conversation_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
