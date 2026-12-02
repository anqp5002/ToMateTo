"""Assistant contracts on PostgreSQL. S10-prefixed case IDs follow the group 4.4 guide."""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Connection, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from starlette.testclient import TestClient
from tests.support.factories import insert_post, insert_user

from tomateto._stubs.clock import Clock, FixedClock
from tomateto._stubs.errors import IntegrationError
from tomateto.business.assistant.assistant_service import AssistantService
from tomateto.business.identity.config import IdentityConfig
from tomateto.business.identity.session_token_service import SessionTokenService
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.dataaccess.content.dish_repo import DishRepository
from tomateto.dataaccess.content.restaurant_repo import RestaurantRepository
from tomateto.dataaccess.discovery.search_repository import SearchRepository
from tomateto.dataaccess.identity.account_repository import AccountRepository
from tomateto.dataaccess.schema import dishes, posts
from tomateto.domain.assistant.chat import ChatMessage
from tomateto.domain.value.principal import Principal
from tomateto.integration.ai_adapter import AiAdapterFake, AiCompletion, AiProvider, PromptContext
from tomateto.main import app as discovery_app


def _service(db: Session, clock: Clock, adapter: AiProvider) -> AssistantService:
    return AssistantService(
        db,
        clock,
        adapter,
        WriteAuthorizationPolicy(),
        nearby_reader=SearchRepository(db),
        excluded_user_ids=frozenset(),
    )


DRAFT_MUTATION = """mutation Draft($id: ID!) { useAssistantDraft(messageId: $id) {
  dishName caption restaurantName recipe { ingredients instructions }
} }"""


@pytest.fixture
def draft_client(
    db_connection: Connection, identity_config: IdentityConfig, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    factory = sessionmaker(
        bind=db_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    with TestClient(discovery_app) as client:
        discovery_app.state.graphql_session_factory = factory
        yield client


def _read_draft(
    client: TestClient, db: Session, config: IdentityConfig, viewer: int | None, message_id: int
) -> dict[str, Any]:
    headers = {}
    if viewer is not None:
        account = AccountRepository(db).find_by_id(viewer)
        assert account is not None
        token = SessionTokenService(config, Clock()).issue(account).raw
        headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/graphql",
        headers=headers,
        json={"query": DRAFT_MUTATION, "variables": {"id": str(message_id)}},
    )
    assert response.status_code == 200
    result = response.json()
    assert isinstance(result, dict)
    return result


@pytest.mark.parametrize(
    "caption",
    [
        pytest.param(" Món ăn sáng ", id="S10-TC-BE-1901-four-fields"),
        pytest.param(None, id="S10-TC-BE-1904-read-only"),
    ],
)
def test_reading_own_draft_returns_four_fields_without_creating_a_post(
    db_session: Session,
    clock: FixedClock,
    draft_client: TestClient,
    identity_config: IdentityConfig,
    caption: str | None,
) -> None:
    owner = insert_user(db_session.connection())
    dish = DishRepository(db_session).upsert("Phở bò")
    restaurant = RestaurantRepository(db_session).create("Quán A")
    provider = AiAdapterFake(
        AiCompletion(
            "Đề xuất",
            dish_ids=(dish.id,),
            restaurant_ids=(restaurant.id,),
            draft={
                "dishName": " pho bo ",
                "caption": caption,
                "recipe": {"ingredients": [" Bánh phở "], "instructions": ["Nấu nước dùng"]},
                "restaurantName": "Quan A",
                "uploads": ["discard"],
            },
        )
    )
    reply = (
        _service(db_session, clock, provider)
        .ask("Làm bản nháp cho món phở", None, Principal(owner, uuid4(), 0))
        .message
    )
    assert reply.status == "OK"
    assert reply.post_draft is not None and "uploads" not in reply.post_draft
    count_posts = select(func.count()).select_from(posts)
    before = db_session.scalar(count_posts)

    result = _read_draft(draft_client, db_session, identity_config, owner, reply.id)
    assert result == {
        "data": {
            "useAssistantDraft": {
                "dishName": "Phở bò",
                "caption": caption.strip() if caption else None,
                "restaurantName": "Quán A",
                "recipe": {"ingredients": ["Bánh phở"], "instructions": ["Nấu nước dùng"]},
            }
        }
    }
    assert db_session.scalar(count_posts) == before
    assert len(provider.calls) == 1


@pytest.mark.parametrize(
    ("scenario", "code", "field_code"),
    [
        pytest.param("other_owner", "FORBIDDEN", "OWNER_REQUIRED", id="S10-TC-BE-1902-other-owner"),
        pytest.param("no_draft", "NOT_FOUND", "RESOURCE_MISSING", id="S10-TC-BE-1903-no-draft"),
        pytest.param("deleted_dish", "NOT_FOUND", "RESOURCE_MISSING", id="O-07-deleted-dish"),
        pytest.param("guest", "UNAUTHENTICATED", None, id="guest"),
    ],
)
def test_draft_errors_return_no_data(
    db_session: Session,
    clock: FixedClock,
    draft_client: TestClient,
    identity_config: IdentityConfig,
    scenario: str,
    code: str,
    field_code: str | None,
) -> None:
    owner = insert_user(db_session.connection())
    dish = DishRepository(db_session).upsert("Phở bò")
    provider = AiAdapterFake(
        AiCompletion(
            "Gợi ý phở",
            dish_ids=(dish.id,),
            draft=None if scenario == "no_draft" else {"dishName": dish.name},
        )
    )
    reply = (
        _service(db_session, clock, provider)
        .ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
        .message
    )
    assert reply.status == "OK"
    viewer: int | None = owner
    if scenario == "other_owner":
        viewer = insert_user(db_session.connection())
    elif scenario == "guest":
        viewer = None
    elif scenario == "deleted_dish":
        db_session.execute(dishes.delete().where(dishes.c.id == dish.id))

    result = _read_draft(draft_client, db_session, identity_config, viewer, reply.id)
    assert result["data"] is None
    assert len(result["errors"]) == 1
    extensions = result["errors"][0]["extensions"]
    assert extensions["code"] == code
    if field_code is not None:
        assert extensions["fieldErrors"][0]["code"] == field_code


@pytest.mark.parametrize(
    ("missing_dish", "missing_restaurant", "expected_text"),
    [
        pytest.param(True, False, "Quán gợi ý: Quán B.", id="S10-TC-BE-1805-unknown-dish"),
        pytest.param(
            False, True, "Bạn có thể tham khảo món Bún bò.", id="S10-TC-BE-1805-unknown-place"
        ),
        pytest.param(
            False,
            False,
            "Bạn có thể tham khảo món Bún bò. Quán gợi ý: Quán B.",
            id="TC-BE-1801-mixed-references",
        ),
    ],
)
def test_reply_keeps_only_visible_posts_and_existing_catalog_references(
    db_session: Session,
    clock: FixedClock,
    missing_dish: bool,
    missing_restaurant: bool,
    expected_text: str,
) -> None:
    owner = insert_user(db_session.connection())
    blocked = insert_user(db_session.connection())
    db_session.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:blocked, :owner)"),
        {"owner": owner, "blocked": blocked},
    )
    dish = DishRepository(db_session).upsert("Bún bò")
    restaurant = RestaurantRepository(db_session).create("Quán B")
    hidden = DishRepository(db_session).upsert("Món bài ẩn")
    private = DishRepository(db_session).upsert("Món bài bị chặn")
    hidden_post = insert_post(
        db_session.connection(), user_id=owner, dish_id=hidden.id, is_hidden=True
    )
    blocked_post = insert_post(db_session.connection(), user_id=blocked, dish_id=private.id)
    provider = AiAdapterFake(
        AiCompletion(
            "Món tưởng tượng, Quán tưởng tượng, Món bài ẩn, Món bài bị chặn",
            post_ids=(hidden_post, blocked_post, 2**80),
            dish_ids=(2**53,) if missing_dish else (dish.id, 2**53),
            restaurant_ids=(2**53,) if missing_restaurant else (restaurant.id, 2**53),
        )
    )
    service = _service(db_session, clock, provider)
    reply = service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0)).message
    assert reply.status == "OK"
    assert reply.content == expected_text


def test_tc_be_1904_unusable_draft_is_discarded_but_valid_reply_is_saved(
    db_session: Session, clock: FixedClock
) -> None:
    owner = insert_user(db_session.connection())
    dish = DishRepository(db_session).upsert("Bún bò")
    provider = AiAdapterFake(
        AiCompletion(
            "Gợi ý món", dish_ids=(dish.id,), draft={"dishName": "   ", "uploads": ["discard"]}
        )
    )
    count_posts = select(func.count()).select_from(posts)
    before = db_session.scalar(count_posts)
    reply = (
        _service(db_session, clock, provider)
        .ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
        .message
    )
    assert reply.status == "OK" and reply.content == "Bạn có thể tham khảo món Bún bò."
    assert reply.post_draft is None
    assert db_session.scalar(count_posts) == before


def test_tc_be_1807_fallback_rechecks_posts_in_case_they_became_hidden(
    db_session: Session, clock: FixedClock
) -> None:
    owner = insert_user(db_session.connection())
    visible = DishRepository(db_session).upsert("Món còn công khai")
    to_hide = DishRepository(db_session).upsert("Món vừa bị ẩn")
    insert_post(db_session.connection(), user_id=owner, dish_id=visible.id)
    hidden_post = insert_post(db_session.connection(), user_id=owner, dish_id=to_hide.id)

    class FailingProvider:
        def complete(self, context: PromptContext) -> AiCompletion:
            assert {post.dish_id for post in context.posts} == {visible.id, to_hide.id}
            with db_session.begin():
                db_session.execute(
                    posts.update().where(posts.c.id == hidden_post).values(is_hidden=True)
                )
            raise IntegrationError("Trợ lý đang bận.")

    service = _service(db_session, clock, FailingProvider())
    with pytest.raises(IntegrationError) as error:
        service.ask("Gợi ý món", None, Principal(owner, uuid4(), 0))
    assert error.value.field_errors[0].code == "AI_UNAVAILABLE"
    reply = db_session.scalar(select(ChatMessage).where(ChatMessage.role == "assistant"))
    assert reply is not None and reply.status == "FALLBACK"
    assert reply.content == "Bạn có thể tham khảo món Món còn công khai."
