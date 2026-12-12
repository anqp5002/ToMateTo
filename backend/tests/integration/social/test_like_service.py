"""Test S9.1 `SocialInteractionService.set_like` trên PostgreSQL thật (`db.testing`).

Bao phủ TC-BE-1301 (idempotent + unlike khi chưa like), TC-BE-1302 (ghi outbox
`PostLiked` cùng transaction → `InMemoryBus` → consumer Notification tạo T17,
không tự thông báo, bài ẩn/chặn → NOT_FOUND, like lại tạo thông báo thứ 2),
TC-BE-1303 (20 bài → số truy vấn bảng `likes` ≤ 2).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import (
    DbPostCardsLookup,
    DbPostVisibility,
    deliver_outbox,
    seed_author_post,
    sync_sequences,
)
from tests.support.factories import insert_block, insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.errors import (
    NOT_FOUND,
    UNAUTHENTICATED,
    AuthorizationError,
    NotFoundError,
)
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.testing import InMemoryBus
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.notification.consumers.post_liked import register_notification_consumers
from tomateto.services.notification.dataaccess.notification_repository import (
    NotificationRepository,
)
from tomateto.services.notification.domain.notification import NotificationType
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummaryBuilder
from tomateto.services.social.business.social_interaction_service import (
    LikeStateData,
    SocialInteractionService,
)
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.events import SocialEvents


def _principal(user_id: int) -> Principal:
    return Principal(user_id=user_id, jti=uuid4(), version=1)


def _build_service(db_session: Session) -> SocialInteractionService:
    return SocialInteractionService(
        session=db_session,
        transaction=TransactionManager(db_session),
        policy=WriteAuthorizationPolicy(),
        post_visibility=DbPostVisibility(db_session),
        likes=LikeRepository(db_session),
        collections=CollectionRepository(db_session),
        block_filter=BlockFilter(BlockRepository(db_session)),
        clock=FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )


def _count_rows(
    db_session: Session, table_name: str, where_sql: str, params: dict[str, int]
) -> int:
    total = db_session.scalar(text(f"SELECT count(*) FROM {table_name} WHERE {where_sql}"), params)  # noqa: S608
    return int(total or 0)


def test_tc_be_1301_set_like_idempotent_and_unlike_when_not_liked(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1301: gọi `set_like` lặp cùng tham số trả cùng kết quả, T12 vẫn 1 dòng."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    other_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)
    service = _build_service(session)

    bus = InMemoryBus()
    register_notification_consumers(bus)

    # Khách chưa đăng nhập bị chặn bởi WriteAuthorizationPolicy -> UNAUTHENTICATED.
    with pytest.raises(AuthorizationError) as guest_exc:
        service.set_like(post_id, True, None)
    assert guest_exc.value.code == UNAUTHENTICATED

    first = service.set_like(post_id, True, _principal(liker_id))
    assert first == LikeStateData(post_id=post_id, liked=True, like_count=1)

    second = service.set_like(post_id, True, _principal(liker_id))
    assert second == LikeStateData(post_id=post_id, liked=True, like_count=1)
    assert _count_rows(session, "likes", "post_id = :p", {"p": post_id}) == 1

    delivered = deliver_outbox(session, bus)
    assert len(delivered) == 1
    assert delivered[0].type == "PostLiked"
    assert _count_rows(session, "notifications", "user_id = :u", {"u": author_id}) == 1

    # Unlike khi chưa like là no-op (changed=False), không làm đổi số đếm.
    never_liked = service.set_like(post_id, False, _principal(other_id))
    assert never_liked == LikeStateData(post_id=post_id, liked=False, like_count=1)
    assert _count_rows(session, "likes", "post_id = :p", {"p": post_id}) == 1

    # Bỏ thích bởi người đã thích -> like_count về 0.
    unliked = service.set_like(post_id, False, _principal(liker_id))
    assert unliked == LikeStateData(post_id=post_id, liked=False, like_count=0)
    assert _count_rows(session, "likes", "post_id = :p", {"p": post_id}) == 0
    deliver_outbox(session, bus)
    assert _count_rows(session, "notifications", "user_id = :u", {"u": author_id}) == 1


def test_tc_be_1302_like_notifications_self_hidden_blocked_and_relike(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1302: A like B → 1 LIKE; B tự like → 0; bài ẩn/chặn → NOT_FOUND; like lại → 2."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    blocked_user_id = insert_user(conn)
    visible_post = insert_post(conn, user_id=author_id)
    hidden_post = insert_post(conn, user_id=author_id, is_hidden=True)

    # Tác giả chặn `blocked_user_id` -> người bị chặn thấy NOT_FOUND (không lộ FORBIDDEN).
    insert_block(conn, blocker_id=author_id, blocked_id=blocked_user_id)

    service = _build_service(session)
    bus = InMemoryBus()
    register_notification_consumers(bus)

    # A like bài B -> outbox PostLiked -> deliver -> đúng 1 thông báo LIKE cho B.
    state = service.set_like(visible_post, True, _principal(liker_id))
    assert state == LikeStateData(post_id=visible_post, liked=True, like_count=1)
    deliver_outbox(session, bus)
    notif_page = NotificationRepository(session).list_by_user(author_id, PageRequest.default())
    assert len(notif_page.items) == 1
    assert notif_page.items[0].type is NotificationType.LIKE
    assert notif_page.items[0].actor_id == liker_id
    assert notif_page.items[0].post_id == visible_post

    # B tự like bài mình -> 0 thông báo thêm.
    self_state = service.set_like(visible_post, True, _principal(author_id))
    assert self_state.like_count == 2
    deliver_outbox(session, bus)
    assert _count_rows(session, "notifications", "user_id = :u", {"u": author_id}) == 1

    # Bài is_hidden=true -> NOT_FOUND.
    with pytest.raises(NotFoundError) as hidden_exc:
        service.set_like(hidden_post, True, _principal(liker_id))
    assert hidden_exc.value.code == NOT_FOUND

    # Tác giả bị chặn -> NOT_FOUND (không phải FORBIDDEN).
    with pytest.raises(NotFoundError) as blocked_exc:
        service.set_like(visible_post, True, _principal(blocked_user_id))
    assert blocked_exc.value.code == NOT_FOUND

    # Like -> bỏ like -> like lại -> sinh thông báo thứ 2 (hành vi v1 được ghi nhận).
    service.set_like(visible_post, False, _principal(liker_id))
    service.set_like(visible_post, True, _principal(liker_id))
    deliver_outbox(session, bus)
    assert _count_rows(session, "notifications", "user_id = :u", {"u": author_id}) == 2


def test_tc_be_1302_outbox_failure_rolls_back_like_atomically(
    session: Session,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outbox nằm cùng transaction với T12: lỗi ghi outbox phải rollback cả lượt thích."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    def _failing_publish(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("Mô phỏng lỗi ghi outbox")

    monkeypatch.setattr(SocialEvents, "publish_post_liked", _failing_publish)
    service = _build_service(session)

    with pytest.raises(RuntimeError, match="Mô phỏng lỗi ghi outbox"):
        service.set_like(post_id, True, _principal(liker_id))

    assert _count_rows(session, "likes", "post_id = :p", {"p": post_id}) == 0
    assert (session.scalar(text("SELECT count(*) FROM outbox WHERE type = 'PostLiked'")) or 0) == 0


def test_tc_be_1303_20_posts_like_query_count_bounded(
    session: Session,  # noqa: F811
) -> None:
    """TC-BE-1303 (NFR-11): 20 bài viết -> tổng truy vấn bảng `likes` ≤ 2 (không N+1)."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn, display_name="Đầu bếp 20 món")
    session.execute(
        text("UPDATE users SET public_profile_fields = '{displayName}' WHERE id = :id"),
        {"id": author_id},
    )
    viewer_id = insert_user(conn)
    other_id = insert_user(conn)
    post_ids = [insert_post(conn, user_id=author_id, caption=f"Món số {idx}") for idx in range(20)]
    for idx, pid in enumerate(post_ids):
        seed_author_post(session, post_id=pid, author_id=author_id, caption=f"Món số {idx}")

    likes = LikeRepository(session)
    for idx, pid in enumerate(post_ids):
        if idx % 2 == 0:
            likes.set_state(viewer_id, pid, True)
        if idx % 3 == 0:
            likes.set_state(other_id, pid, True)
    session.flush()

    post_repo = SocialPostRepository(session, post_cards=DbPostCardsLookup(session))
    page = post_repo.list_by_author(
        author_id,
        PageRequest(first=20),
        viewer_id,
        excluded_user_ids=frozenset(),
    )
    assert len(page.post_ids) == 20
    views = post_repo.read(page.post_ids, viewer_id, excluded_user_ids=frozenset())

    builder = PostSummaryBuilder(session)
    with count_queries(conn) as query_log:
        summaries = builder.build(viewer_id, list(views.values()))

    like_queries = query_log.matching("likes")
    print(f"[TC-BE-1303] total_queries={query_log.count}, like_queries={len(like_queries)}")
    assert len(summaries) == 20
    assert len(like_queries) <= 2, f"Số truy vấn bảng likes = {len(like_queries)} > 2"
    assert query_log.count <= 5, f"Tổng số truy vấn PostSummaryBuilder = {query_log.count} > 5"

    expected_liked = {pid for idx, pid in enumerate(post_ids) if idx % 2 == 0}
    for summary in summaries:
        assert summary.liked_by_me is (summary.post_id in expected_liked)
        assert summary.author_display_name == "Đầu bếp 20 món"


def test_social_schema_set_like_graphql_execute_sync(
    session: Session,  # noqa: F811
) -> None:
    """Kiểm GraphQL `build_social_schema().execute_sync` cho `setLike` và độ sạch schema."""
    from dataclasses import dataclass

    from tomateto.service_kit.graphql_context import RequestContext, SessionVerifier
    from tomateto.services.social.contracts import PostVisibility
    from tomateto.services.social.presentation.graphql.social_schema import build_social_schema

    @dataclass
    class _Scope:
        session: Session
        session_verifier: SessionVerifier
        post_visibility: PostVisibility

    class _UnusedVerifier:
        def verify_session(self, raw_token: str) -> Principal:
            raise AssertionError("Không dùng trong test này")

    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    schema = build_social_schema()
    sdl = str(schema)
    for forbidden_field in ("email", "phone", "passwordHash"):
        assert forbidden_field not in sdl

    clock = FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    scope = _Scope(
        session=session,
        session_verifier=_UnusedVerifier(),
        post_visibility=DbPostVisibility(session),
    )
    mutation = """
        mutation SetLike($postId: ID!, $liked: Boolean!) {
            setLike(postId: $postId, liked: $liked) {
                postId
                liked
                likeCount
            }
        }
    """

    guest_ctx = RequestContext(None, scope, clock)
    guest_res = schema.execute_sync(
        mutation,
        variable_values={"postId": str(post_id), "liked": True},
        context_value=guest_ctx,
    )
    assert guest_res.errors is not None
    assert guest_res.errors[0].extensions == {"code": UNAUTHENTICATED}

    user_ctx = RequestContext(_principal(liker_id), scope, clock)
    ok_res = schema.execute_sync(
        mutation,
        variable_values={"postId": str(post_id), "liked": True},
        context_value=user_ctx,
    )
    assert ok_res.errors is None
    assert ok_res.data == {
        "setLike": {"postId": str(post_id), "liked": True, "likeCount": 1},
    }
