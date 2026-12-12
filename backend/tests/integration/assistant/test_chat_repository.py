"""Assistant persistence against the shared PostgreSQL fixture."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine
from sqlalchemy.orm import Session
from tests.support.factories import insert_user

from tomateto.service_kit.clock import FixedClock
from tomateto.services.discovery.dataaccess.assistant.chat_repository import (
    AssistantConversationRepository,
    ReplyResult,
)
from tomateto.services.discovery.domain.assistant.chat import ChatMessage


def test_owner_and_versioned_reply(db_session: Session) -> None:
    now = datetime(2026, 11, 18, tzinfo=UTC)
    owner = insert_user(db_session.connection())
    other = insert_user(db_session.connection())
    repo = AssistantConversationRepository(db_session, FixedClock(now))
    chat = repo.create_session(owner)
    assert repo.find_session(chat.id, other) is None
    question = repo.save_message(
        ChatMessage(session_id=chat.id, role="user", content="Phở?", status="OK"), owner
    )
    first = repo.claim_reply(question.id, owner, now, 30)
    assert first.state == "CLAIMED"
    assert repo.claim_reply(question.id, owner, now, 30).state == "BUSY"
    later = now + timedelta(seconds=31)
    second = repo.claim_reply(question.id, owner, later, 30)
    assert second.processing_version == first.processing_version + 1
    assert not repo.complete_reply(
        first.reply_id, owner, first.processing_version, ReplyResult("OK", "old"), later
    )
    assert repo.complete_reply(
        second.reply_id, owner, second.processing_version, ReplyResult("OK", "new"), later
    )
    assert repo.find_message(second.reply_id, other) is None
    stored = repo.find_message(second.reply_id, owner)
    assert stored is not None
    assert stored.content == "new"


def test_history_and_delete_stay_with_owner(db_session: Session) -> None:
    import pytest

    from tomateto.service_kit.domain_errors import ValidationError
    from tomateto.service_kit.legacy_pagination import PageRequest

    owner = insert_user(db_session.connection())
    other = insert_user(db_session.connection())
    repo = AssistantConversationRepository(db_session)
    chat = repo.create_session(owner)
    for content in ("first", "second", "third"):
        repo.save_message(
            ChatMessage(session_id=chat.id, role="user", content=content, status="OK"), owner
        )
    page = repo.list_messages(chat.id, owner, PageRequest(first=2))
    assert [message.content for message in page.items] == ["third", "second"]
    assert page.has_next and page.next_cursor is not None
    next_page = repo.list_messages(chat.id, owner, PageRequest(first=2, after=page.next_cursor))
    assert [message.content for message in next_page.items] == ["first"]
    assert not repo.list_messages(chat.id, other, PageRequest(first=2)).items
    with pytest.raises(ValidationError):
        repo.list_messages(chat.id, other, PageRequest(first=2, after=page.next_cursor))
    assert not repo.delete_session(chat.id, other)
    assert repo.delete_session(chat.id, owner)
    assert repo.find_session(chat.id, owner) is None


def test_concurrent_claims_have_one_winner(db_engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with factory.begin() as session:
        owner = insert_user(session.connection())
        repo = AssistantConversationRepository(session)
        chat = repo.create_session(owner)
        question = repo.save_message(
            ChatMessage(session_id=chat.id, role="user", content="question", status="OK"), owner
        )
        chat_id, question_id = chat.id, question.id
    barrier = Barrier(2)

    def claim() -> str:
        with factory.begin() as session:
            barrier.wait(timeout=10)
            repo = AssistantConversationRepository(session)
            return repo.claim_reply(question_id, owner, datetime.now(tz=UTC), 30).state

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            states = list(executor.map(lambda _: claim(), range(2)))
        assert sorted(states) == ["BUSY", "CLAIMED"]
    finally:
        with factory.begin() as session:
            AssistantConversationRepository(session).delete_session(chat_id, owner)
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})
