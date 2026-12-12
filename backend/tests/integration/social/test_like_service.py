"""Test S9.1 `SocialInteractionService.set_like` trên PostgreSQL thật.

Bao phủ TC-BE-1301 (idempotent + unlike khi chưa like), TC-BE-1302 (thông báo
LIKE cùng transaction, không tự thông báo, bài ẩn/chặn → NOT_FOUND, like lại
tạo thông báo thứ 2), TC-BE-1303 (20 bài → số truy vấn bảng `likes` ≤ 2).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from tests.support.factories import insert_block, insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.post.post_summary_builder import PostSummaryBuilder
from tomateto.business.social.block_filter import BlockFilter
from tomateto.business.social.social_interaction_service import (
    LikeStateData,
    SocialInteractionService,
)
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository
from tomateto.dataaccess.social.notification_repository import NotificationRepository
from tomateto.domain.social.notification import Notification, NotificationType
from tomateto.domain.value.principal import Principal
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.domain_errors import (
    NOT_FOUND,
    UNAUTHENTICATED,
    AuthorizationError,
    NotFoundError,
)
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.service_kit.transaction import TransactionManager


def _principal(user_id: int) -> Principal:
    return Principal(user_id=user_id, jti=uuid4(), version=1)


def _build_service(
    session: Session,
    *,
    notifications: NotificationRepository | None = None,
) -> SocialInteractionService:
    return SocialInteractionService(
        session=session,
        transaction=TransactionManager(session),
        policy=WriteAuthorizationPolicy(),
        posts=SocialPostRepository(session),
        likes=LikeRepository(session),
        notifications=notifications or NotificationRepository(session),
        collections=CollectionRepository(session),
        block_filter=BlockFilter(BlockRepository(session)),
        clock=FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )


def _count_rows(session: Session, table_name: str, where_sql: str, params: dict[str, int]) -> int:
    total = session.scalar(text(f"SELECT count(*) FROM {table_name} WHERE {where_sql}"), params)  # noqa: S608
    return int(total or 0)


def test_tc_be_1301_set_like_idempotent_and_unlike_when_not_liked(db_session: Session) -> None:
    """TC-BE-1301: gọi `set_like` lặp cùng tham số trả cùng kết quả, T12 vẫn 1 dòng."""
    conn = db_session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    other_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)
    service = _build_service(db_session)

    # Khách chưa đăng nhập bị chặn bởi WriteAuthorizationPolicy -> UNAUTHENTICATED.
    with pytest.raises(AuthorizationError) as guest_exc:
        service.set_like(post_id, True, None)
    assert guest_exc.value.code == UNAUTHENTICATED

    first = service.set_like(post_id, True, _principal(liker_id))
    assert first == LikeStateData(post_id=post_id, liked=True, like_count=1)

    second = service.set_like(post_id, True, _principal(liker_id))
    assert second == LikeStateData(post_id=post_id, liked=True, like_count=1)
    assert _count_rows(db_session, "likes", "post_id = :p", {"p": post_id}) == 1
    assert _count_rows(db_session, "notifications", "user_id = :u", {"u": author_id}) == 1

    # Unlike khi chưa like là no-op (changed=False), không làm đổi số đếm.
    never_liked = service.set_like(post_id, False, _principal(other_id))
    assert never_liked == LikeStateData(post_id=post_id, liked=False, like_count=1)
    assert _count_rows(db_session, "likes", "post_id = :p", {"p": post_id}) == 1

    # Bỏ thích bởi người đã thích -> like_count về 0.
    unliked = service.set_like(post_id, False, _principal(liker_id))
    assert unliked == LikeStateData(post_id=post_id, liked=False, like_count=0)
    assert _count_rows(db_session, "likes", "post_id = :p", {"p": post_id}) == 0


def test_tc_be_1302_like_notifications_self_hidden_blocked_and_relike(
    db_session: Session,
) -> None:
    """TC-BE-1302: A like B → 1 LIKE; B tự like → 0; bài ẩn/chặn → NOT_FOUND; like lại → 2."""
    conn = db_session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    blocked_user_id = insert_user(conn)
    visible_post = insert_post(conn, user_id=author_id)
    hidden_post = insert_post(conn, user_id=author_id, is_hidden=True)

    # Tác giả chặn `blocked_user_id` -> người bị chặn thấy NOT_FOUND (không lộ FORBIDDEN).
    insert_block(conn, blocker_id=author_id, blocked_id=blocked_user_id)

    service = _build_service(db_session)

    # A like bài B -> đúng 1 thông báo LIKE cho B.
    state = service.set_like(visible_post, True, _principal(liker_id))
    assert state == LikeStateData(post_id=visible_post, liked=True, like_count=1)
    notif_page = NotificationRepository(db_session).list_by_user(author_id, PageRequest.default())
    assert len(notif_page.items) == 1
    assert notif_page.items[0].type is NotificationType.LIKE
    assert notif_page.items[0].actor_id == liker_id
    assert notif_page.items[0].post_id == visible_post

    # B tự like bài mình -> 0 thông báo thêm.
    self_state = service.set_like(visible_post, True, _principal(author_id))
    assert self_state.like_count == 2
    assert _count_rows(db_session, "notifications", "user_id = :u", {"u": author_id}) == 1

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
    assert _count_rows(db_session, "notifications", "user_id = :u", {"u": author_id}) == 2


def test_tc_be_1302_notification_failure_rolls_back_like_atomically(db_session: Session) -> None:
    """Thông báo nằm cùng transaction với T12: lỗi ghi thông báo phải rollback cả lượt thích."""
    conn = db_session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    class _FailingNotificationRepo(NotificationRepository):
        def save(self, notification: Notification) -> Notification:
            raise RuntimeError("Mô phỏng lỗi ghi T17")

    service = _build_service(db_session, notifications=_FailingNotificationRepo(db_session))

    with pytest.raises(RuntimeError, match="Mô phỏng lỗi ghi T17"):
        service.set_like(post_id, True, _principal(liker_id))

    assert _count_rows(db_session, "likes", "post_id = :p", {"p": post_id}) == 0
    assert _count_rows(db_session, "notifications", "user_id = :u", {"u": author_id}) == 0


def test_tc_be_1303_20_posts_like_query_count_bounded(
    db_connection: Connection,
    db_session: Session,
) -> None:
    """TC-BE-1303 (NFR-11): 20 bài viết -> tổng truy vấn bảng `likes` ≤ 2 (không N+1)."""
    author_id = insert_user(db_connection, display_name="Đầu bếp 20 món")
    db_session.execute(
        text("UPDATE users SET public_profile_fields = '{displayName}' WHERE id = :id"),
        {"id": author_id},
    )
    viewer_id = insert_user(db_connection)
    other_id = insert_user(db_connection)
    post_ids = [
        insert_post(db_connection, user_id=author_id, caption=f"Món số {idx}") for idx in range(20)
    ]

    likes = LikeRepository(db_session)
    for idx, pid in enumerate(post_ids):
        if idx % 2 == 0:
            likes.set_state(viewer_id, pid, True)
        if idx % 3 == 0:
            likes.set_state(other_id, pid, True)
    db_session.flush()

    post_repo = SocialPostRepository(db_session)
    page = post_repo.list_by_author(
        author_id,
        PageRequest(first=20),
        viewer_id,
        excluded_user_ids=frozenset(),
    )
    assert len(page.post_ids) == 20
    views = post_repo.read(page.post_ids, viewer_id, excluded_user_ids=frozenset())

    builder = PostSummaryBuilder(db_session)
    with count_queries(db_connection) as query_log:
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


def test_social_schema_set_like_graphql_execute_sync(db_session: Session) -> None:
    """Kiểm GraphQL `build_social_schema().execute_sync` cho `setLike` và độ sạch schema."""
    from dataclasses import dataclass

    from tomateto.presentation.graphql.context import RequestContext, SessionVerifier
    from tomateto.presentation.graphql.social.social_schema import build_social_schema

    @dataclass
    class _Scope:
        session: Session
        session_verifier: SessionVerifier

    class _UnusedVerifier:
        def verify_session(self, raw_token: str) -> Principal:
            raise AssertionError("Không dùng trong test này")

    conn = db_session.connection()
    author_id = insert_user(conn)
    liker_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)

    schema = build_social_schema()
    sdl = str(schema)
    for forbidden_field in ("email", "phone", "passwordHash"):
        assert forbidden_field not in sdl

    clock = FixedClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    scope = _Scope(session=db_session, session_verifier=_UnusedVerifier())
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
