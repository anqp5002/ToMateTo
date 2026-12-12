"""Tổng hợp `PostSummary` từ adapter/read model: ảnh, allowlist, số truy vấn cố định."""

from __future__ import annotations

from uuid import uuid4

from db.testing import engine, session  # noqa: F401
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import (
    DbPostCardsLookup,
    DbUserProfileLookup,
    seed_author_post,
    sync_sequences,
)
from tests.support.factories import insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.principal import Principal
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummaryBuilder
from tomateto.services.social.business.profile_query_service import ProfileQueryService


def _asset(connection: Connection, *, owner_id: int, suffix: str) -> str:
    asset_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO media_assets (id, owner_id, purpose, state, provider, storage_key,"
            " url, input_size_bytes, stored_size_bytes, mime_type, width, height, expires_at)"
            " VALUES (:id, :owner, 'POST', 'PENDING', 'test', :key, :url, 10, 10,"
            " 'image/png', 10, 10, now() + interval '1 day')"
        ),
        {
            "id": asset_id,
            "owner": owner_id,
            "key": f"{asset_id}{suffix}",
            "url": f"/media/{asset_id}",
        },
    )
    return f"/media/{asset_id}"


def _attach(connection: Connection, *, post_id: int, owner_id: int, position: int) -> str:
    url = _asset(connection, owner_id=owner_id, suffix=f"-{position}")
    connection.execute(
        text(
            "INSERT INTO post_images (post_id, media_id, position)"
            " SELECT :post, id, :position FROM media_assets WHERE url = :url"
        ),
        {"post": post_id, "position": position, "url": url},
    )
    return url


def _principal(user_id: int) -> Principal:
    return Principal(user_id=user_id, jti=uuid4(), version=0)


def test_first_image_url_uses_lowest_position(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    connection = session.connection()
    author = insert_user(connection, display_name="Đầu bếp")
    post = insert_post(connection, user_id=author, caption="Bánh xèo")
    later = _attach(connection, post_id=post, owner_id=author, position=4)
    earliest = _attach(connection, post_id=post, owner_id=author, position=1)

    views = SocialPostRepository(session, post_cards=DbPostCardsLookup(session)).read(
        [post], None, excluded_user_ids=frozenset()
    )
    summary = PostSummaryBuilder(session).build(None, list(views.values()))[0]

    assert summary.first_image_url == earliest
    assert summary.first_image_url != later
    assert summary.comment_count == 0


def test_first_image_url_is_null_without_images(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    connection = session.connection()
    author = insert_user(connection)
    post = insert_post(connection, user_id=author)

    views = SocialPostRepository(session, post_cards=DbPostCardsLookup(session)).read(
        [post], None, excluded_user_ids=frozenset()
    )
    summary = PostSummaryBuilder(session).build(None, list(views.values()))[0]

    assert summary.first_image_url is None


def test_avatar_url_follows_author_allowlist(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    connection = session.connection()
    open_author = insert_user(connection, display_name="Công khai")
    closed_author = insert_user(connection, display_name="Riêng tư")
    open_post = insert_post(connection, user_id=open_author)
    closed_post = insert_post(connection, user_id=closed_author)
    avatar = _asset(connection, owner_id=open_author, suffix="-avatar")
    closed_avatar = _asset(connection, owner_id=closed_author, suffix="-closed")
    for user_id, fields, url in (
        (open_author, ["displayName", "avatarUrl"], avatar),
        (closed_author, ["displayName"], closed_avatar),
    ):
        connection.execute(
            text("UPDATE users SET public_profile_fields = :f WHERE id = :id"),
            {"f": fields, "id": user_id},
        )
        connection.execute(
            text(
                "UPDATE users SET avatar_media_id ="
                " (SELECT id FROM media_assets WHERE url = :url) WHERE id = :id"
            ),
            {"url": url, "id": user_id},
        )

    profiles = DbUserProfileLookup(session)
    profile_service = ProfileQueryService(session, profiles=profiles)
    open_profile = profile_service.profile(open_author, None)
    closed_profile = profile_service.profile(closed_author, None)
    assert open_profile.avatar_url == avatar
    assert closed_profile.avatar_url is None

    repository = SocialPostRepository(session, post_cards=DbPostCardsLookup(session))
    views = repository.read([open_post, closed_post], None, excluded_user_ids=frozenset())
    summaries = {
        summary.post_id: summary
        for summary in PostSummaryBuilder(session).build(None, list(views.values()))
    }

    assert summaries[open_post].author_display_name == "Công khai"
    assert summaries[closed_post].author_display_name == "Riêng tư"


def test_profile_posts_query_count_is_constant(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    connection = session.connection()
    author = insert_user(connection, display_name="Tác giả")
    other_author = insert_user(connection, display_name="Tác giả 2")
    viewer = insert_user(connection)
    single = [insert_post(connection, user_id=author)]
    many = [insert_post(connection, user_id=other_author) for _ in range(5)]
    img_single = _attach(connection, post_id=single[0], owner_id=author, position=0)
    img_many0 = _attach(connection, post_id=many[0], owner_id=other_author, position=0)

    seed_author_post(session, post_id=single[0], author_id=author, first_image_url=img_single)
    for idx, pid in enumerate(many):
        seed_author_post(
            session,
            post_id=pid,
            author_id=other_author,
            first_image_url=img_many0 if idx == 0 else None,
        )

    profiles = DbUserProfileLookup(session)
    cards = DbPostCardsLookup(session)
    with count_queries(connection) as one_log:
        one_page = ProfileQueryService(session, profiles=profiles, post_cards=cards).profile_posts(
            author, PageRequest(first=10), _principal(viewer)
        )
    with count_queries(connection) as many_log:
        many_page = ProfileQueryService(session, profiles=profiles, post_cards=cards).profile_posts(
            other_author, PageRequest(first=10), _principal(viewer)
        )

    print(f"[H1] profilePosts 1 post={one_log.count} 5 posts={many_log.count}")
    assert len(one_page.items) == 1
    assert len(many_page.items) == 5
    assert one_log.count == many_log.count
    assert one_page.items[0].first_image_url is not None
