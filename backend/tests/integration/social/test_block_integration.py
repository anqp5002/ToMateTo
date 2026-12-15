from dataclasses import dataclass
from typing import cast
from uuid import uuid4

from db.testing import engine, session  # noqa: F401
from graphql import GraphQLObjectType, build_schema
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import (
    DbPostCardsLookup,
    DbPostVisibility,
    DbUserProfileLookup,
    seed_author_post,
    sync_sequences,
)
from tests.support.factories import insert_post, insert_user
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.graphql_context import RequestContext, RequestScope
from tomateto.service_kit.principal import Principal
from tomateto.services.social.contracts import PostCardsLookup, PostVisibility, UserProfileLookup
from tomateto.services.social.dataaccess.follow_repository import FollowRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.presentation.graphql.social_schema import build_social_schema


@dataclass
class Scope:
    session: Session
    user_profile_lookup: UserProfileLookup
    post_visibility: PostVisibility
    post_cards_lookup: PostCardsLookup


def test_tc_be_n0601_and_1406_block_unblock(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    conn = session.connection()
    author, viewer = insert_user(conn), insert_user(conn)
    post = insert_post(conn, user_id=author)
    seed_author_post(session, post_id=post, author_id=author)
    LikeRepository(session).set_state(viewer, post, True)
    FollowRepository(session).set_state(viewer, author, True)
    conn.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:a, :v)"),
        {"a": author, "v": viewer},
    )
    schema = build_social_schema()
    private_fields = {"email", "phone", "passwordHash"}
    for output_type in build_schema(str(schema)).type_map.values():
        if isinstance(output_type, GraphQLObjectType):
            assert private_fields.isdisjoint(output_type.fields), output_type.name

    def context() -> RequestContext:
        scope = Scope(
            session=session,
            user_profile_lookup=DbUserProfileLookup(session),
            post_visibility=DbPostVisibility(session),
            post_cards_lookup=DbPostCardsLookup(session),
        )
        return RequestContext(Principal(viewer, uuid4(), 0), cast(RequestScope, scope), Clock())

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
    assert LikeRepository(session).is_liked(viewer, post)
    assert FollowRepository(session).is_following(viewer, author)
    profile = schema.execute_sync(operations[0], context_value=context())
    assert not profile.errors and profile.data is not None
    assert profile.data["profile"]["postCount"] == 1
