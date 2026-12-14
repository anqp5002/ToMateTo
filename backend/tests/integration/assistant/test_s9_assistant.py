"""Assistant S9 behavior with PostgreSQL and a controlled AI adapter."""

from uuid import uuid4

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from tests.support.factories import insert_dish, insert_post, insert_user

from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.domain.value.principal import Principal
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.domain_errors import IntegrationError, NotFoundError
from tomateto.services.discovery.business.assistant.assistant_service import AssistantService
from tomateto.services.discovery.dataaccess.discovery.search_repository import SearchRepository
from tomateto.services.discovery.domain.assistant.chat import ChatMessage
from tomateto.services.discovery.integration.ai_adapter import (
    AiAdapter,
    AiAdapterFake,
    AiCompletion,
    PromptContext,
)


class AdapterOutsideTransaction(AiAdapterFake):
    def __init__(self, session: Session, response: AiCompletion) -> None:
        super().__init__(response)
        self._session = session

    def complete(self, context: PromptContext) -> AiCompletion:
        assert not self._session.in_transaction()
        return super().complete(context)


def test_assistant_uses_public_context_and_calls_ai_outside_transaction(
    db_session: Session,
) -> None:
    owner = insert_user(db_session.connection())
    blocked = insert_user(db_session.connection())
    dish = insert_dish(db_session.connection(), name="Món công khai")
    post = insert_post(db_session.connection(), user_id=owner, dish_id=dish)
    blocked_post = insert_post(db_session.connection(), user_id=blocked)
    adapter = AdapterOutsideTransaction(db_session, AiCompletion("Đề xuất", post_ids=(post,)))
    service = AssistantService(
        db_session,
        Clock(),
        adapter,
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(db_session),
        excluded_user_ids=frozenset({blocked}),
    )
    result = service.ask("Gợi ý món ăn", None, Principal(owner, uuid4(), 0))
    assert result.message.status == "OK"
    assert "Món công khai" in result.message.content
    assert adapter.calls and {item.post_id for item in adapter.calls[0].posts} == {post}
    assert blocked_post not in {item.post_id for item in adapter.calls[0].posts}


def test_assistant_failure_records_fallback_and_owner_isolation(db_session: Session) -> None:
    owner = insert_user(db_session.connection())
    other = insert_user(db_session.connection())
    insert_post(db_session.connection(), user_id=owner)
    service = AssistantService(
        db_session,
        Clock(),
        AiAdapterFake(),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(db_session),
        excluded_user_ids=frozenset(),
    )
    with pytest.raises(IntegrationError):
        service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
    reply = db_session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
    assert reply is not None and reply.status == "FALLBACK"
    with pytest.raises(NotFoundError):
        service.retry(reply.id, Principal(other, uuid4(), 0))


def test_unconfigured_ai_records_fallback_and_returns_integration_error(
    db_session: Session,
) -> None:
    owner = insert_user(db_session.connection())
    insert_post(db_session.connection(), user_id=owner)
    service = AssistantService(
        db_session,
        Clock(),
        AiAdapter(),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(db_session),
        excluded_user_ids=frozenset(),
    )
    with pytest.raises(IntegrationError):
        service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
    reply = db_session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
    assert reply is not None and reply.status == "FALLBACK" and reply.content


def test_late_ai_result_cannot_replace_newer_service_reply(db_engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime, timedelta
    from threading import Event

    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from tomateto.services.discovery.dataaccess.assistant.chat_repository import (
        AssistantConversationRepository,
        ReplyResult,
    )

    class MutableClock(Clock):
        def __init__(self, instant: datetime) -> None:
            self.instant = instant

        def now(self) -> datetime:
            return self.instant

    class DelayedProvider:
        def __init__(self, post_id: int) -> None:
            self.started = Event()
            self.release = Event()
            self.post_id = post_id

        def complete(self, context: PromptContext) -> AiCompletion:
            self.started.set()
            if not self.release.wait(timeout=10):
                raise TimeoutError("Provider was not released")
            return AiCompletion("old response", post_ids=(self.post_id,))

    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    instant = datetime.now(tz=UTC)
    clock = MutableClock(instant)
    with factory.begin() as session:
        owner = insert_user(session.connection())
        dish = insert_dish(session.connection())
        post = insert_post(session.connection(), user_id=owner, dish_id=dish)
    principal = Principal(owner, uuid4(), 0)
    adapter = DelayedProvider(post)
    session_id: int | None = None
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:

            def ask() -> str:
                with factory() as session:
                    service = AssistantService(
                        session,
                        clock,
                        adapter,
                        WriteAuthorizationPolicy(),
                        nearby_reader=SearchRepository(session),
                        excluded_user_ids=frozenset(),
                    )
                    return service.ask("Gợi ý món", None, principal).message.content

            future = executor.submit(ask)
            try:
                assert adapter.started.wait(timeout=10)
                with factory.begin() as session:
                    question = session.scalar(select(ChatMessage).where(ChatMessage.role == "user"))
                    assert question is not None
                    session_id = question.session_id
                    clock.instant = instant + timedelta(seconds=31)
                    repo = AssistantConversationRepository(session, clock)
                    current = repo.claim_reply(question.id, owner, clock.now(), 30)
                    assert current.processing_version == 2
                    assert repo.complete_reply(
                        current.reply_id,
                        owner,
                        current.processing_version,
                        ReplyResult("OK", "Câu trả lời mới"),
                        clock.now(),
                    )
            finally:
                adapter.release.set()
            assert future.result(timeout=10) == "Câu trả lời mới"
        with factory() as session:
            stored = session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
            assert stored is not None and stored.processing_version == 2
            assert stored.content == "Câu trả lời mới"
    finally:
        adapter.release.set()
        with factory.begin() as session:
            if session_id is not None:
                AssistantConversationRepository(session, clock).delete_session(session_id, owner)
            session.execute(text("DELETE FROM posts WHERE id = :id"), {"id": post})
            session.execute(text("DELETE FROM dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})
