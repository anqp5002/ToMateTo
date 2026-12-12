"""Adapter Discovery → Post card: lọc hiện/ẩn/chặn và số truy vấn cố định."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session
from tests.support.factories import insert_block, insert_post, insert_user
from tests.support.query_counter import count_queries

from tomateto.bootstrap.search_post_cards import (
    ProjectionSearchPostCards,
    build_search_post_cards,
)
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.principal import Principal
from tomateto.services.content.contracts import AuthorSummary, ViewerPostState
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.business.search_view import SearchViewService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.search_details import SearchDetailsRepository
from tomateto.services.discovery.dataaccess.search_repository import SearchRepository


class _TestAuthorLookup:
    def __init__(self, session: Session) -> None:
        self._session = session

    def batch_get(
        self, author_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, AuthorSummary]:
        del viewer_id
        if not author_ids:
            return {}
        rows = self._session.execute(
            text(
                "SELECT u.id, u.display_name, u.public_profile_fields, ma.url AS avatar_url "
                "FROM users u LEFT JOIN media_assets ma ON ma.id = u.avatar_media_id "
                "WHERE u.id = ANY(:ids)"
            ),
            {"ids": list(author_ids)},
        ).mappings()
        result: dict[int, AuthorSummary] = {}
        for row in rows:
            fields = set(row["public_profile_fields"] or ())
            result[int(row["id"])] = AuthorSummary(
                user_id=int(row["id"]),
                display_name=str(row["display_name"]) if "displayName" in fields else None,
                avatar_url=(
                    str(row["avatar_url"])
                    if "avatarUrl" in fields and row["avatar_url"] is not None
                    else None
                ),
            )
        return result


class _TestViewerStateLookup:
    def __init__(self, session: Session) -> None:
        self._session = session

    def batch_get(
        self, post_ids: Sequence[int], *, viewer_id: int | None = None
    ) -> Mapping[int, ViewerPostState]:
        if not post_ids:
            return {}
        rows = self._session.execute(
            text(
                "SELECT p.id, "
                "(SELECT count(*) FROM likes l WHERE l.post_id = p.id) AS like_count, "
                "EXISTS(SELECT 1 FROM likes l WHERE l.post_id = p.id AND l.user_id = :viewer) "
                "AS is_liked "
                "FROM posts p WHERE p.id = ANY(:ids)"
            ),
            {"ids": list(post_ids), "viewer": viewer_id},
        ).mappings()
        return {
            int(row["id"]): ViewerPostState(
                post_id=int(row["id"]),
                like_count=int(row["like_count"]),
                is_liked=bool(row["is_liked"]) if viewer_id is not None else None,
                is_saved=False if viewer_id is not None else None,
            )
            for row in rows
        }


class _TestBlockLookup:
    def __init__(self, session: Session) -> None:
        self._session = session

    def for_viewer(self, viewer_id: int) -> frozenset[int]:
        rows = self._session.scalars(
            text(
                "SELECT blocked_id FROM user_blocks WHERE blocker_id = :viewer "
                "UNION "
                "SELECT blocker_id FROM user_blocks WHERE blocked_id = :viewer"
            ),
            {"viewer": viewer_id},
        )
        return frozenset(int(uid) for uid in rows)


def _insert_asset(connection: Connection, *, owner_id: int, suffix: str = "") -> str:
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


def _attach_image(connection: Connection, *, post_id: int, owner_id: int, position: int) -> str:
    url = _insert_asset(connection, owner_id=owner_id, suffix=f"-{position}")
    connection.execute(
        text(
            "INSERT INTO post_images (post_id, media_id, position)"
            " SELECT :post, id, :position FROM media_assets WHERE url = :url"
        ),
        {"post": post_id, "position": position, "url": url},
    )
    return url


def _like(connection: Connection, *, user_id: int, post_id: int) -> None:
    connection.execute(
        text("INSERT INTO likes (user_id, post_id) VALUES (:user, :post)"),
        {"user": user_id, "post": post_id},
    )


def _public_fields(connection: Connection, *, user_id: int, fields: list[str]) -> None:
    connection.execute(
        text("UPDATE users SET public_profile_fields = :fields WHERE id = :id"),
        {"fields": fields, "id": user_id},
    )


class _Scope:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.session_verifier = _Verifier()


class _Verifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("Không dùng trong test này")


def _context(session: Session) -> RequestContext:
    return RequestContext(None, _Scope(session), Clock())


def test_cards_include_public_fields_and_drop_hidden_or_blocked(session: Session) -> None:
    connection = session.connection()
    author = insert_user(connection, display_name="Tác giả công khai")
    hidden_author = insert_user(connection, display_name="Tác giả ẩn")
    blocked_author = insert_user(connection, display_name="Tác giả bị chặn")
    viewer = insert_user(connection, display_name="Người xem")
    _public_fields(connection, user_id=author, fields=["displayName", "avatarUrl"])
    _public_fields(connection, user_id=blocked_author, fields=["displayName"])

    visible = insert_post(connection, user_id=author, caption="Bánh xèo giòn")
    image_url = _attach_image(connection, post_id=visible, owner_id=author, position=0)
    _like(connection, user_id=viewer, post_id=visible)
    _like(connection, user_id=blocked_author, post_id=visible)
    hidden = insert_post(connection, user_id=hidden_author, caption="Bài ẩn", is_hidden=True)
    blocked = insert_post(connection, user_id=blocked_author, caption="Bài bị chặn")
    insert_block(connection, blocker_id=viewer, blocked_id=blocked_author)

    cards = ProjectionSearchPostCards(
        session,
        author_lookup=_TestAuthorLookup(session),
        viewer_state_lookup=_TestViewerStateLookup(session),
        block_lookup=_TestBlockLookup(session),
    ).build_search_cards([visible, hidden, blocked], viewer, excluded_user_ids=frozenset())

    assert set(cards) == {visible}
    card = cards[visible]
    assert card.id == str(visible)
    assert card.dish_name
    assert card.caption == "Bánh xèo giòn"
    assert [image.url for image in card.images] == [image_url]
    assert (card.author.id, card.author.display_name) == (str(author), "Tác giả công khai")
    assert card.author.avatar_url is None
    assert card.like_count == 2
    assert card.is_liked_by_viewer is True
    assert card.is_saved_by_viewer is False


def test_author_allowlist_hides_display_name_and_excluded_ids_are_dropped(
    session: Session,
) -> None:
    connection = session.connection()
    secretive = insert_user(connection, display_name="Không công khai")
    excluded = insert_user(connection, display_name="Bị loại")
    post_a = insert_post(connection, user_id=secretive, caption="Riêng tư")
    post_b = insert_post(connection, user_id=excluded, caption="Loại")

    cards = ProjectionSearchPostCards(session).build_search_cards(
        [post_a, post_b], None, excluded_user_ids=frozenset({excluded})
    )

    assert set(cards) == {post_a}
    assert cards[post_a].author.display_name is None
    assert cards[post_a].author.avatar_url is None
    assert cards[post_a].is_liked_by_viewer is None


def test_avatar_url_follows_the_allowlist(session: Session) -> None:
    connection = session.connection()
    shown = insert_user(connection, display_name="Có ảnh")
    hidden = insert_user(connection, display_name="Ẩn ảnh")
    shown_post = insert_post(connection, user_id=shown, caption="Có ảnh đại diện")
    hidden_post = insert_post(connection, user_id=hidden, caption="Không ảnh")
    avatar_url = _insert_asset(connection, owner_id=shown, suffix="-avatar")
    hidden_avatar_url = _insert_asset(connection, owner_id=hidden, suffix="-avatar")
    for user_id, fields, url in (
        (shown, ["displayName", "avatarUrl"], avatar_url),
        (hidden, ["displayName"], hidden_avatar_url),
    ):
        _public_fields(connection, user_id=user_id, fields=fields)
        connection.execute(
            text(
                "UPDATE users SET avatar_media_id ="
                " (SELECT id FROM media_assets WHERE url = :url) WHERE id = :id"
            ),
            {"url": url, "id": user_id},
        )

    cards = ProjectionSearchPostCards(
        session,
        author_lookup=_TestAuthorLookup(session),
        viewer_state_lookup=_TestViewerStateLookup(session),
        block_lookup=_TestBlockLookup(session),
    ).build_search_cards([shown_post, hidden_post], None, excluded_user_ids=frozenset())

    assert cards[shown_post].author.avatar_url == avatar_url
    assert cards[hidden_post].author.avatar_url is None


def test_search_view_refills_with_the_adapter(session: Session) -> None:
    """`SearchViewService` không còn `INTEGRATION_UNAVAILABLE` khi đã có adapter."""
    connection = session.connection()
    author = insert_user(connection, display_name="Tác giả tìm kiếm")
    post = insert_post(connection, user_id=author, caption="Bánh canh cua")
    now = datetime.now(tz=UTC)
    rm = ReadModelRepository(session)
    rm.upsert_dish(1, "Phở bò", updated_at=now)
    rm.upsert_search_document(
        post_id=post,
        author_id=author,
        dish_id=1,
        dish_name="Phở bò",
        caption="Bánh canh cua",
        tags=[],
        restaurant_id=None,
        restaurant_name=None,
        first_image_url=None,
        is_hidden=False,
        created_at=now,
        updated_at=now,
    )
    service = SearchViewService(
        DiscoverySearchService(SearchRepository(session)),
        SearchDetailsRepository(session),
        ProjectionSearchPostCards(session),
    )

    result = service.search(
        "bánh canh cua", PageRequest(first=10), None, excluded_user_ids=frozenset()
    )

    assert [hit.item_id for hit in result.page.items] == [post]
    assert result.posts[post].caption == "Bánh canh cua"


def test_query_count_is_constant_for_a_page(session: Session) -> None:
    connection = session.connection()
    author = insert_user(connection)
    post_ids = [insert_post(connection, user_id=author) for _ in range(5)]
    adapter = ProjectionSearchPostCards(session)

    with count_queries(connection) as single:
        assert (
            len(adapter.build_search_cards(post_ids[:1], None, excluded_user_ids=frozenset())) == 1
        )
    with count_queries(connection) as whole_page:
        assert len(adapter.build_search_cards(post_ids, None, excluded_user_ids=frozenset())) == 5

    print(f"[T3] one_card_queries={single.count} page_queries={whole_page.count}")
    assert single.count == whole_page.count == 1
    # Ảnh nằm trong cùng câu SQL (CTE `imgs`), không phải truy vấn riêng từng bài.
    assert len(whole_page.matching("from post_images")) == 1


def test_factory_uses_request_session(session: Session) -> None:
    connection = session.connection()
    author = insert_user(connection)
    post = insert_post(connection, user_id=author)
    adapter = build_search_post_cards(_context(session))

    assert set(adapter.build_search_cards([post], None, excluded_user_ids=frozenset())) == {post}


def test_empty_page_skips_the_database(session: Session) -> None:
    with count_queries(session.connection()) as log:
        assert (
            ProjectionSearchPostCards(session).build_search_cards(
                [], None, excluded_user_ids=frozenset()
            )
            == {}
        )
    assert log.count == 0
