from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import DbPostCardsLookup, sync_sequences
from tests.support.factories import insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummaryBuilder
from tomateto.services.social.contracts import PostCard
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository


def _views(db_session: Session, post_ids: list[int], viewer: int | None) -> list[PostCard]:
    return list(
        SocialPostRepository(db_session, post_cards=DbPostCardsLookup(db_session))
        .read(post_ids, viewer, excluded_user_ids=frozenset())
        .values()
    )


def test_tc_be_1404_batch_summary(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    connection = session.connection()
    author = insert_user(connection, display_name="Tác giả")
    connection.execute(
        text("UPDATE users SET public_profile_fields = '{displayName}' WHERE id = :id"),
        {"id": author},
    )
    viewer = insert_user(connection)
    ids = [insert_post(connection, user_id=author, caption="x" * 150) for _ in range(20)]
    LikeRepository(session).set_state(viewer, ids[0], True)
    collections = CollectionRepository(session)
    collection = collections.create_default(viewer)
    collections.add_item(collection.id, ids[1])

    with count_queries(connection) as queries:
        views = _views(session, ids, viewer)
        result = PostSummaryBuilder(session).build(viewer, views)
    print(f"builder 20 posts: {queries.count} queries")
    assert queries.count <= 5
    assert [p.post_id for p in result] == ids
    assert result[0].liked_by_me and not result[1].liked_by_me
    assert result[1].saved_by_me and not result[0].saved_by_me
    assert result[0].like_count == 1 and result[0].author_display_name == "Tác giả"
    assert result[0].caption_excerpt == "x" * 140
    guest = PostSummaryBuilder(session).build(None, _views(session, ids, None))
    assert all(not p.liked_by_me and not p.saved_by_me for p in guest)
