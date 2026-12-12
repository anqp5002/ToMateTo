"""Assistant S9 behavior with PostgreSQL read models and a controlled AI adapter."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from tests.support.factories import insert_dish, insert_user

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import IntegrationError, NotFoundError
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.services.discovery.business.assistant_service import AssistantService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository
from tomateto.services.discovery.domain.chat import ChatMessage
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


def _seed_doc(
    session: Session,
    *,
    post_id: int,
    author_id: int,
    dish_id: int,
    dish_name: str = "Món công khai",
) -> None:
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(dish_id, dish_name, updated_at=now)
    rm.upsert_search_document(
        post_id=post_id,
        author_id=author_id,
        dish_id=dish_id,
        dish_name=dish_name,
        caption=None,
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )


def test_assistant_uses_public_context_and_calls_ai_outside_transaction(
    session: Session,
) -> None:
    owner = 1
    blocked = 2
    dish = 101
    post = 201
    blocked_post = 202
    _seed_doc(session, post_id=post, author_id=owner, dish_id=dish, dish_name="Món công khai")
    _seed_doc(
        session, post_id=blocked_post, author_id=blocked, dish_id=102, dish_name="Món bị chặn"
    )
    adapter = AdapterOutsideTransaction(session, AiCompletion("Đề xuất", post_ids=(post,)))
    service = AssistantService(
        session,
        Clock(),
        adapter,
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(session),
        excluded_user_ids=frozenset({blocked}),
    )
    result = service.ask("Gợi ý món ăn", None, Principal(owner, uuid4(), 0))
    assert result.message.status == "OK"
    assert "Món công khai" in result.message.content
    assert adapter.calls and {item.post_id for item in adapter.calls[0].posts} == {post}
    assert blocked_post not in {item.post_id for item in adapter.calls[0].posts}


def test_assistant_failure_records_fallback_and_owner_isolation(session: Session) -> None:
    owner = 1
    other = 2
    _seed_doc(session, post_id=203, author_id=owner, dish_id=103)
    service = AssistantService(
        session,
        Clock(),
        AiAdapterFake(),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(session),
        excluded_user_ids=frozenset(),
    )
    with pytest.raises(IntegrationError):
        service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
    reply = session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
    assert reply is not None and reply.status == "FALLBACK"
    with pytest.raises(NotFoundError):
        service.retry(reply.id, Principal(other, uuid4(), 0))


def test_unconfigured_ai_records_fallback_and_returns_integration_error(
    session: Session,
) -> None:
    owner = 1
    _seed_doc(session, post_id=204, author_id=owner, dish_id=104)
    service = AssistantService(
        session,
        Clock(),
        AiAdapter(),
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(session),
        excluded_user_ids=frozenset(),
    )
    with pytest.raises(IntegrationError):
        service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
    reply = session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
    assert reply is not None and reply.status == "FALLBACK" and reply.content


def test_late_ai_result_cannot_replace_newer_service_reply(engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from threading import Event

    from tomateto.services.discovery.dataaccess.chat_repository import (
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

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    instant = datetime.now(tz=UTC)
    clock = MutableClock(instant)
    post = 9201
    with factory.begin() as session:
        owner = insert_user(session.connection())
        dish = insert_dish(session.connection())
        _seed_doc(session, post_id=post, author_id=owner, dish_id=dish)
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
            session.execute(text("DELETE FROM search_documents WHERE post_id = :id"), {"id": post})
            session.execute(text("DELETE FROM rm_dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM dishes WHERE id = :id"), {"id": dish})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})
