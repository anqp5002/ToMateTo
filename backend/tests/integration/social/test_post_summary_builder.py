from datetime import UTC, datetime

from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user
from tests.support.query_counter import count_queries
from tomateto._stubs.post_repository import PostRow
from tomateto.business.post.post_summary_builder import PostSummaryBuilder
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository


def test_tc_be_1404_batch_summary(db_session: Session) -> None:
    connection = db_session.connection()
    author = insert_user(connection, display_name="Tác giả")
    viewer = insert_user(connection)
    now = datetime.now(UTC)
    ids = [insert_post(connection, user_id=author, caption="x" * 150) for _ in range(20)]
    posts = [PostRow(id=i, author_id=author, caption="x" * 150, created_at=now) for i in ids]
    LikeRepository(db_session).set_state(viewer, ids[0], True)
    collections = CollectionRepository(db_session)
    collection = collections.create_default(viewer)
    collections.add_item(collection.id, ids[1])
    with count_queries(connection) as queries:
        result = PostSummaryBuilder(db_session).build(viewer, posts)
    print(f"builder 20 posts: {queries.count} queries")
    assert queries.count <= 5
    assert [p.post_id for p in result] == ids
    assert result[0].liked_by_me and not result[1].liked_by_me
    assert result[1].saved_by_me and not result[0].saved_by_me
    assert result[0].like_count == 1 and result[0].author_display_name == "Tác giả"
    assert result[0].caption_excerpt == "x" * 140
    guest = PostSummaryBuilder(db_session).build(None, posts)
    assert all(not p.liked_by_me and not p.saved_by_me for p in guest)
