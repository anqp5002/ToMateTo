from dataclasses import dataclass
from typing import cast
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user
from tomateto.dataaccess.social.follow_repository import FollowRepository
from tomateto.dataaccess.social.like_repository import LikeRepository
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext, RequestScope
from tomateto.presentation.graphql.social.social_schema import build_social_schema
from tomateto.service_kit.clock import Clock


@dataclass
class Scope:
    session: Session


def test_tc_be_n0601_and_1406_block_unblock(db_session: Session) -> None:
    conn = db_session.connection()
    author, viewer = insert_user(conn), insert_user(conn)
    post = insert_post(conn, user_id=author)
    LikeRepository(db_session).set_state(viewer, post, True)
    FollowRepository(db_session).set_state(viewer, author, True)
    conn.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:a, :v)"),
        {"a": author, "v": viewer},
    )
    schema = build_social_schema()
    assert all(name not in str(schema) for name in ("email", "phone", "passwordHash"))

    def context() -> RequestContext:
        return RequestContext(
            Principal(viewer, uuid4(), 0), cast(RequestScope, Scope(db_session)), Clock()
        )

    operations = [
        f'{{ profile(userId: "{author}") {{ id postCount }} }}',
        f'{{ profilePosts(userId: "{author}") {{ edges {{ node {{ postId }} }} }} }}',
        f'mutation {{ setLike(postId: "{post}", liked: true) {{ liked }} }}',
        f'mutation {{ savePost(postId: "{post}") {{ saved }} }}',
    ]
    for operation in operations:
        result = schema.execute_sync(operation, context_value=context())
        assert result.errors and result.errors[0].extensions is not None
        assert result.errors[0].extensions["code"] == "NOT_FOUND"
    conn.execute(
        text("DELETE FROM user_blocks WHERE blocker_id=:a AND blocked_id=:v"),
        {"a": author, "v": viewer},
    )
    result = schema.execute_sync(operations[1], context_value=context())
    assert not result.errors and result.data is not None
    assert result.data["profilePosts"]["edges"][0]["node"]["postId"] == str(post)
    assert LikeRepository(db_session).is_liked(viewer, post)
    assert FollowRepository(db_session).is_following(viewer, author)
    profile = schema.execute_sync(operations[0], context_value=context())
    assert not profile.errors and profile.data is not None
    assert profile.data["profile"]["postCount"] == 1
