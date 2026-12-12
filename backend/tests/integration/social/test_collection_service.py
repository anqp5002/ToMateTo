"""Test S9.2 `CollectionService` và luồng lưu/bỏ lưu trên PostgreSQL thật (`db.testing`).

Bao phủ TC-BE-1305..1308, tự tạo bộ mặc định khi chưa có, phân trang
`collectionItems` theo cursor `(added_at, post_id)` và dựng `PostSummary` theo lô.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import (
    DbPostCardsLookup,
    DbPostVisibility,
    seed_author_post,
    sync_sequences,
)
from tests.support.factories import insert_block, insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.errors import (
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
    AuthorizationError,
    NotFoundError,
    ValidationError,
)
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.collection_service import CollectionService
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummaryBuilder
from tomateto.services.social.business.social_interaction_service import (
    SaveStateData,
    SocialInteractionService,
)
from tomateto.services.social.contracts import PostCardsLookup, PostVisibility
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository


def _principal(user_id: int) -> Principal:
    return Principal(user_id=user_id, jti=uuid4(), version=1)


def _build_services(
    db_session: Session,
) -> tuple[SocialInteractionService, CollectionService]:
    tx = TransactionManager(db_session)
    policy = WriteAuthorizationPolicy()
    posts = SocialPostRepository(
        db_session,
        post_visibility=DbPostVisibility(db_session),
        post_cards=DbPostCardsLookup(db_session),
    )
    collections = CollectionRepository(db_session)
    block_filter = BlockFilter(BlockRepository(db_session))
    interaction = SocialInteractionService(
        session=db_session,
        transaction=tx,
        policy=policy,
        post_visibility=posts,
        likes=LikeRepository(db_session),
        collections=collections,
        block_filter=block_filter,
        clock=FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    collection_service = CollectionService(
        session=db_session,
        transaction=tx,
        policy=policy,
        collections=collections,
        posts=posts,
        post_summary_builder=PostSummaryBuilder(db_session),
        block_filter=block_filter,
    )
    return interaction, collection_service


def test_tc_be_1305_save_post_twice_single_row_and_auto_creates_default(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1305: `savePost` hai lần → 1 dòng T15, tự tạo bộ mặc định đúng 1 lần."""
    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn)
    other_id = insert_user(conn)
    author_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)
    hidden_post = insert_post(conn, user_id=author_id, is_hidden=True)

    interaction, collections = _build_services(session)
    repo = CollectionRepository(session)

    # Khách chưa đăng nhập -> UNAUTHENTICATED.
    with pytest.raises(AuthorizationError) as guest_exc:
        interaction.save_post(post_id, None, None)
    assert guest_exc.value.code == UNAUTHENTICATED

    # User chưa có bộ mặc định -> save_post tự create_default, không tạo hai bộ.
    assert repo.find_default(owner_id) is None
    first = interaction.save_post(post_id, None, _principal(owner_id))
    assert first.saved is True
    assert first.collection_id is not None

    second = interaction.save_post(post_id, None, _principal(owner_id))
    assert second == SaveStateData(saved=True, collection_id=first.collection_id)

    default_count = session.scalar(
        text("SELECT count(*) FROM collections WHERE user_id = :u AND is_default = true"),
        {"u": owner_id},
    )
    item_count = session.scalar(
        text("SELECT count(*) FROM collection_items WHERE collection_id = :c AND post_id = :p"),
        {"c": first.collection_id, "p": post_id},
    )
    assert int(default_count or 0) == 1
    assert int(item_count or 0) == 1

    # Lưu lặp vào bộ riêng -> 1 dòng, lần hai vẫn thành công.
    custom = collections.create("Quán ăn đêm", _principal(owner_id))
    assert interaction.save_post(post_id, custom.id, _principal(owner_id)) == SaveStateData(
        saved=True, collection_id=custom.id
    )
    assert interaction.save_post(post_id, custom.id, _principal(owner_id)) == SaveStateData(
        saved=True, collection_id=custom.id
    )
    assert repo.count_items(custom.id) == 1

    # Outbox ghi đúng 2 sự kiện PostSaved (1 cho bộ mặc định, 1 cho bộ riêng).
    saved_events = session.scalar(text("SELECT count(*) FROM outbox WHERE type = 'PostSaved'"))
    assert int(saved_events or 0) == 2

    # Bài ẩn -> NOT_FOUND; bộ của người khác -> NOT_FOUND.
    with pytest.raises(NotFoundError) as hidden_exc:
        interaction.save_post(hidden_post, None, _principal(owner_id))
    assert hidden_exc.value.code == NOT_FOUND

    with pytest.raises(NotFoundError) as foreign_exc:
        interaction.save_post(post_id, custom.id, _principal(other_id))
    assert foreign_exc.value.code == NOT_FOUND


def test_tc_be_1306_remove_saved_post_missing_collection_id_only_removes_default(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1306 (O12): `removeSavedPost` thiếu `collectionId` chỉ bỏ ở bộ mặc định."""
    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn)
    other_id = insert_user(conn)
    author_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    interaction, collections = _build_services(session)
    repo = CollectionRepository(session)

    saved_default = interaction.save_post(post_id, None, _principal(owner_id))
    assert saved_default.collection_id is not None
    custom = collections.create("Cuối tuần", _principal(owner_id))
    interaction.save_post(post_id, custom.id, _principal(owner_id))

    removed = interaction.remove_saved_post(post_id, None, _principal(owner_id))
    assert removed == SaveStateData(saved=False, collection_id=saved_default.collection_id)

    # Đã bỏ khỏi bộ mặc định, nhưng vẫn còn trong bộ riêng "Cuối tuần".
    assert repo.count_items(saved_default.collection_id) == 0
    assert repo.count_items(custom.id) == 1

    # Gọi bỏ lưu trên bộ của người khác -> NOT_FOUND.
    with pytest.raises(NotFoundError) as foreign_exc:
        interaction.remove_saved_post(post_id, custom.id, _principal(other_id))
    assert foreign_exc.value.code == NOT_FOUND

    # Bỏ lưu khi user chưa có bộ mặc định -> no-op.
    noop = interaction.remove_saved_post(post_id, None, _principal(other_id))
    assert noop == SaveStateData(saved=False, collection_id=None)


def test_tc_be_1307_other_collection_not_found_and_default_cannot_rename_or_delete(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1307: bộ người khác → NOT_FOUND; đổi tên/xoá bộ mặc định → FORBIDDEN."""
    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn)
    other_id = insert_user(conn)
    author_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    interaction, collections = _build_services(session)
    repo = CollectionRepository(session)

    saved = interaction.save_post(post_id, None, _principal(owner_id))
    assert saved.collection_id is not None
    default_id = saved.collection_id
    custom = collections.create("Ăn sáng", _principal(owner_id))
    interaction.save_post(post_id, custom.id, _principal(owner_id))

    # `collectionItems` của người khác -> NOT_FOUND.
    with pytest.raises(NotFoundError) as items_exc:
        collections.list_collection_items(custom.id, PageRequest.default(), _principal(other_id))
    assert items_exc.value.code == NOT_FOUND

    # Đổi tên bộ mặc định -> lỗi FORBIDDEN, tên giữ nguyên "Đã lưu".
    with pytest.raises(AuthorizationError) as rename_default_exc:
        collections.rename(default_id, "Tên khác", _principal(owner_id))
    assert rename_default_exc.value.code == FORBIDDEN
    default_after = repo.find_by_id(default_id)
    assert default_after is not None and default_after.name == "Đã lưu"

    # Xoá bộ mặc định -> FORBIDDEN với chuỗi cố định.
    with pytest.raises(AuthorizationError) as delete_default_exc:
        collections.delete(default_id, _principal(owner_id))
    assert delete_default_exc.value.code == FORBIDDEN
    assert delete_default_exc.value.message == "Không thể xoá bộ sưu tập mặc định."
    assert repo.find_by_id(default_id) is not None

    # Đổi tên / xoá bộ của người khác -> NOT_FOUND.
    with pytest.raises(NotFoundError):
        collections.rename(custom.id, "Cướp", _principal(other_id))
    with pytest.raises(NotFoundError):
        collections.delete(custom.id, _principal(other_id))

    # Chủ đổi tên rồi xoá bộ riêng thành công.
    renamed = collections.rename(custom.id, "Ăn trưa", _principal(owner_id))
    assert renamed.name == "Ăn trưa"
    collections.delete(custom.id, _principal(owner_id))
    assert repo.find_by_id(custom.id) is None


def test_tc_be_1308_duplicate_collection_name_returns_validation_failed(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1308: hai bộ cùng tên (chuẩn hoá) → `VALIDATION_FAILED` `DUPLICATE`."""
    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn)
    _, collections = _build_services(session)

    created = collections.create("  Quán   Phở  ", _principal(owner_id))
    assert created.name == "Quán   Phở"

    with pytest.raises(ValidationError) as dup_exc:
        collections.create("quán phở", _principal(owner_id))
    assert dup_exc.value.code == VALIDATION_FAILED
    assert any(
        err.field == "name" and err.code == "DUPLICATE" for err in dup_exc.value.field_errors
    )

    # Tên rỗng sau khi cắt khoảng trắng -> VALIDATION_FAILED.
    with pytest.raises(ValidationError) as empty_exc:
        collections.create("   ", _principal(owner_id))
    assert empty_exc.value.code == VALIDATION_FAILED


def test_collection_items_cursor_pagination_block_filter_and_batch_summary(
    session: Session,  # noqa: F811
) -> None:
    """`collectionItems` phân trang `(added_at, post_id)`, lọc chặn/ẩn, build `PostSummary`."""
    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn)
    author_id = insert_user(conn, display_name="Tác giả A")
    blocked_author = insert_user(conn, display_name="Bị chặn")
    insert_block(conn, blocker_id=owner_id, blocked_id=blocked_author)

    base_time = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    visible_posts = [
        insert_post(
            conn,
            user_id=author_id,
            caption=f"Bài {idx}",
            created_at=base_time + timedelta(minutes=idx),
        )
        for idx in range(5)
    ]
    for idx, pid in enumerate(visible_posts):
        seed_author_post(
            session,
            post_id=pid,
            author_id=author_id,
            caption=f"Bài {idx}",
            created_at=base_time + timedelta(minutes=idx),
        )
    blocked_post = insert_post(conn, user_id=blocked_author, caption="Ẩn do chặn")
    seed_author_post(session, post_id=blocked_post, author_id=blocked_author, caption="Ẩn do chặn")
    hidden_post = insert_post(conn, user_id=author_id, caption="Ẩn", is_hidden=True)
    seed_author_post(
        session, post_id=hidden_post, author_id=author_id, caption="Ẩn", is_hidden=True
    )

    _, collections = _build_services(session)
    col = collections.create("Bộ kiểm phân trang", _principal(owner_id))

    # Chèn trực tiếp với `added_at` xác định (có hai bài trùng giây để kiểm tie-break `post_id`).
    for idx, pid in enumerate([*visible_posts, blocked_post, hidden_post]):
        added_at = base_time + timedelta(seconds=idx if idx < 3 else 3)
        session.execute(
            text(
                "INSERT INTO collection_items (collection_id, post_id, added_at)"
                " VALUES (:cid, :pid, :added_at)"
            ),
            {"cid": col.id, "pid": pid, "added_at": added_at},
        )
    session.flush()

    # Kiểm `saved_collection` trả đúng bộ chứa bài.
    found = collections.saved_collection(visible_posts[0], _principal(owner_id))
    assert found is not None and found.id == col.id
    assert collections.saved_collection(999_999_999, _principal(owner_id)) is None

    # Phân trang hết 5 bài hiển thị (2 + 2 + 1), không có bài ẩn hay bị chặn.
    collected_ids: list[int] = []
    cursor: str | None = None
    with count_queries(conn) as first_page_log:
        page1 = collections.list_collection_items(
            col.id, PageRequest(first=2, after=cursor), _principal(owner_id)
        )
    assert len(first_page_log.matching("likes")) <= 2
    assert len(page1.items) == 2
    assert page1.has_next_page is True
    assert page1.end_cursor is not None
    collected_ids.extend(entry.post.post_id for entry in page1.items)

    page2 = collections.list_collection_items(
        col.id, PageRequest(first=2, after=page1.end_cursor), _principal(owner_id)
    )
    assert len(page2.items) == 2
    assert page2.has_next_page is True
    assert page2.end_cursor is not None
    collected_ids.extend(entry.post.post_id for entry in page2.items)

    page3 = collections.list_collection_items(
        col.id, PageRequest(first=2, after=page2.end_cursor), _principal(owner_id)
    )
    assert len(page3.items) == 1
    assert page3.has_next_page is False
    assert page3.end_cursor is None
    collected_ids.extend(entry.post.post_id for entry in page3.items)

    assert len(collected_ids) == 5
    assert set(collected_ids) == set(visible_posts)
    assert blocked_post not in collected_ids
    assert hidden_post not in collected_ids


def test_social_schema_collection_queries_and_mutations_execute_sync(
    session: Session,  # noqa: F811
) -> None:
    """Kiểm luồng GraphQL đầy đủ cho collection qua `build_social_schema().execute_sync`."""
    from dataclasses import dataclass

    from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
    from tomateto.services.social.presentation.graphql.social_schema import build_social_schema

    @dataclass
    class _Scope:
        session: Session
        session_verifier: SessionVerifier
        post_visibility: PostVisibility
        post_cards_lookup: PostCardsLookup

    class _UnusedVerifier:
        def verify_session(self, raw_token: str) -> Principal:
            raise AssertionError("Không dùng trong test này")

    sync_sequences(session)
    conn = session.connection()
    owner_id = insert_user(conn, display_name="Chủ bộ")
    author_id = insert_user(conn, display_name="Tác giả món")
    post_id = insert_post(conn, user_id=author_id, caption="Bánh mì nóng giòn")
    seed_author_post(session, post_id=post_id, author_id=author_id, caption="Bánh mì nóng giòn")

    schema = build_social_schema()
    clock = FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    ctx = RequestContext(
        _principal(owner_id),
        _Scope(
            session=session,
            session_verifier=_UnusedVerifier(),
            post_visibility=DbPostVisibility(session),
            post_cards_lookup=DbPostCardsLookup(session),
        ),
        clock,
    )

    # 1. savePost thiếu collectionId -> tự tạo bộ mặc định.
    save_res = schema.execute_sync(
        """
        mutation Save($postId: ID!) {
            savePost(postId: $postId) { saved collectionId }
        }
        """,
        variable_values={"postId": str(post_id)},
        context_value=ctx,
    )
    assert save_res.errors is None and save_res.data is not None
    default_id = save_res.data["savePost"]["collectionId"]
    assert save_res.data["savePost"]["saved"] is True
    assert default_id is not None

    # 2. createCollection + trùng tên -> VALIDATION_FAILED + fieldErrors DUPLICATE.
    create_res = schema.execute_sync(
        """
        mutation Create($name: String!) {
            createCollection(input: { name: $name }) { id name isDefault itemCount }
        }
        """,
        variable_values={"name": "Ăn vặt"},
        context_value=ctx,
    )
    assert create_res.errors is None and create_res.data is not None
    custom_id = create_res.data["createCollection"]["id"]
    assert create_res.data["createCollection"]["isDefault"] is False

    dup_res = schema.execute_sync(
        """
        mutation Create($name: String!) {
            createCollection(input: { name: $name }) { id }
        }
        """,
        variable_values={"name": "ăn vặt"},
        context_value=ctx,
    )
    assert dup_res.errors is not None
    assert dup_res.errors[0].extensions is not None
    assert dup_res.errors[0].extensions["code"] == VALIDATION_FAILED
    assert dup_res.errors[0].extensions["fieldErrors"][0]["code"] == "DUPLICATE"

    # 3. deleteCollection bộ mặc định -> FORBIDDEN với chuỗi cố định.
    del_def = schema.execute_sync(
        """
        mutation Del($id: ID!) { deleteCollection(collectionId: $id) { success } }
        """,
        variable_values={"id": default_id},
        context_value=ctx,
    )
    assert del_def.errors is not None
    assert del_def.errors[0].message == "Không thể xoá bộ sưu tập mặc định."
    assert del_def.errors[0].extensions == {"code": FORBIDDEN}

    # 4. myCollections, collectionItems, savedCollection.
    q_res = schema.execute_sync(
        """
        query Inspect($colId: ID!, $postId: ID!) {
            myCollections(page: { first: 10 }) {
                edges { cursor node { id name isDefault itemCount } }
                pageInfo { hasNextPage endCursor }
            }
            collectionItems(collectionId: $colId, page: { first: 10 }) {
                edges { cursor node { postId authorDisplayName captionExcerpt savedByMe } }
                pageInfo { hasNextPage endCursor }
            }
            savedCollection(postId: $postId) { id name isDefault }
        }
        """,
        variable_values={"colId": default_id, "postId": str(post_id)},
        context_value=ctx,
    )
    assert q_res.errors is None and q_res.data is not None
    assert len(q_res.data["myCollections"]["edges"]) == 2
    items = q_res.data["collectionItems"]["edges"]
    assert len(items) == 1
    assert items[0]["node"]["postId"] == str(post_id)
    assert items[0]["node"]["savedByMe"] is True
    assert q_res.data["savedCollection"]["id"] == default_id

    # 5. renameCollection + deleteCollection bộ riêng + removeSavedPost.
    ren_res = schema.execute_sync(
        """
        mutation Ren($id: ID!, $name: String!) {
            renameCollection(input: { collectionId: $id, name: $name }) { id name }
        }
        """,
        variable_values={"id": custom_id, "name": "Ăn khuya"},
        context_value=ctx,
    )
    assert ren_res.errors is None and ren_res.data is not None
    assert ren_res.data["renameCollection"]["name"] == "Ăn khuya"

    del_custom = schema.execute_sync(
        """
        mutation Del($id: ID!) { deleteCollection(collectionId: $id) { success } }
        """,
        variable_values={"id": custom_id},
        context_value=ctx,
    )
    assert del_custom.errors is None
    assert del_custom.data == {"deleteCollection": {"success": True}}

    rem_res = schema.execute_sync(
        """
        mutation Rem($postId: ID!) { removeSavedPost(postId: $postId) { saved collectionId } }
        """,
        variable_values={"postId": str(post_id)},
        context_value=ctx,
    )
    assert rem_res.errors is None
    assert rem_res.data == {"removeSavedPost": {"saved": False, "collectionId": default_id}}
