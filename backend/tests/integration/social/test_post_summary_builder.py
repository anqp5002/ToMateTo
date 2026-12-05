from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.post.post_summary_builder import PostSummaryBuilder
from tomateto.dataaccess.content.post_projection import PostView
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository


def _views(session: Session, post_ids: list[int], viewer: int | None) -> list[PostView]:
    return list(
        SocialPostRepository(session).read(post_ids, viewer, excluded_user_ids=frozenset()).values()
    )


def test_tc_be_1404_batch_summary(db_session: Session) -> None:
    connection = db_session.connection()
    author = insert_user(connection, display_name="Tác giả")
    # O4: `displayName` chỉ công khai khi tác giả bật allowlist; bản thật
    # (`PostProjection.read`) trả `None` nếu thiếu, nên dữ liệu test phải bật.
    connection.execute(
        text("UPDATE users SET public_profile_fields = '{displayName}' WHERE id = :id"),
        {"id": author},
    )
    viewer = insert_user(connection)
    ids = [insert_post(connection, user_id=author, caption="x" * 150) for _ in range(20)]
    LikeRepository(db_session).set_state(viewer, ids[0], True)
    collections = CollectionRepository(db_session)
    collection = collections.create_default(viewer)
    collections.add_item(collection.id, ids[1])

    with count_queries(connection) as queries:
        views = _views(db_session, ids, viewer)
        result = PostSummaryBuilder(db_session).build(viewer, views)
    print(f"builder 20 posts: {queries.count} queries")
    assert queries.count <= 5
    assert [p.post_id for p in result] == ids
    assert result[0].liked_by_me and not result[1].liked_by_me
    assert result[1].saved_by_me and not result[0].saved_by_me
    assert result[0].like_count == 1 and result[0].author_display_name == "Tác giả"
    assert result[0].caption_excerpt == "x" * 140
    guest = PostSummaryBuilder(db_session).build(None, _views(db_session, ids, None))
    assert all(not p.liked_by_me and not p.saved_by_me for p in guest)
