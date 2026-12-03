"""Chat retention: conversations untouched for CHAT_RETENTION_DAYS go, with
their messages; anything newer stays."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from app import config
from app.jobs import chat_retention
from app.models import ChatConversation, ChatMessage, JobRun
from app.services import chat, ingest_scheduler


def test_the_api_runs_retention_nightly_itself(client, db, two):
    """Not just a script someone must remember: the scheduler's own loop runs
    it, so the privacy policy's promise holds with nothing else deployed."""
    assert ingest_scheduler.JOBS["chat_retention"].every == timedelta(hours=24)
    stale = client.post("/chat", json={"message": "old"}, headers=two.a).json()
    _age(db, stale["conversation_id"], config.CHAT_RETENTION_DAYS + 1)

    assert "chat_retention" in ingest_scheduler.run_due_jobs()

    db.expire_all()
    assert db.get(ChatConversation, stale["conversation_id"]) is None
    (run,) = db.scalars(select(JobRun).where(JobRun.job == "chat_retention")).all()
    assert (run.affected, run.error) == (1, None)


def _age(db, conversation_id: int, days: float) -> None:
    db.execute(
        text("UPDATE chat_conversations SET last_message_at = :t WHERE id = :c"),
        {"t": datetime.now(UTC) - timedelta(days=days), "c": conversation_id},
    )
    db.commit()


def test_stale_conversations_go_with_their_messages_and_fresh_ones_stay(client, db, two):
    stale = client.post("/chat", json={"message": "old"}, headers=two.a).json()
    fresh = client.post("/chat", json={"message": "new"}, headers=two.a).json()
    edge = client.post("/chat", json={"message": "edge"}, headers=two.b).json()
    _age(db, stale["conversation_id"], config.CHAT_RETENTION_DAYS + 1)
    _age(db, edge["conversation_id"], config.CHAT_RETENTION_DAYS - 1)

    assert chat_retention.main() == 1

    db.expire_all()
    left = set(db.scalars(select(ChatConversation.id)))
    assert left == {fresh["conversation_id"], edge["conversation_id"]}
    orphaned = db.scalar(
        select(func.count())
        .select_from(ChatMessage)
        .where(ChatMessage.conversation_id == stale["conversation_id"])
    )
    assert orphaned == 0


def test_writing_again_keeps_a_conversation(client, db, two):
    first = client.post("/chat", json={"message": "hello"}, headers=two.a).json()
    _age(db, first["conversation_id"], config.CHAT_RETENTION_DAYS + 1)
    client.post(
        "/chat",
        json={"message": "still here", "conversation_id": first["conversation_id"]},
        headers=two.a,
    )
    assert chat.drop_stale(db) == 0
