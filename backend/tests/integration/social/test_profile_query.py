from datetime import UTC, datetime
from uuid import uuid4

import pytest
from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import (
    DbUserProfileLookup,
    seed_author_post,
    sync_sequences,
)
from tests.support.factories import insert_post, insert_user
from tomateto.service_kit.errors import NotFoundError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.principal import Principal
from tomateto.services.social.business.profile_query_service import ProfileQueryService


def test_tc_be_1401_profile_allowlist(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    conn = session.connection()
    user = insert_user(conn, display_name="Name")
    conn.execute(
        text("UPDATE users SET bio='Bio', public_profile_fields='{}' WHERE id=:id"), {"id": user}
    )
    service = ProfileQueryService(session, profiles=DbUserProfileLookup(session))
    guest = service.profile(user, None)
    assert guest.visible_fields == [] and guest.bio is None and guest.display_name is None
    owner = service.profile(user, Principal(user, uuid4(), 0))
    assert owner.display_name == "Name" and owner.bio == "Bio"


def test_tc_be_1402_and_1403_visibility_and_pagination(session: Session) -> None:  # noqa: F811
    sync_sequences(session)
    conn = session.connection()
    author = insert_user(conn)
    viewer = insert_user(conn)
    base_time = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    ids = [insert_post(conn, user_id=author, created_at=base_time) for _ in range(5)]
    for pid in ids:
        seed_author_post(session, post_id=pid, author_id=author, created_at=base_time)
    hidden = insert_post(conn, user_id=author, is_hidden=True)
    seed_author_post(session, post_id=hidden, author_id=author, is_hidden=True)

    profiles = DbUserProfileLookup(session)
    service = ProfileQueryService(session, profiles=profiles)
    principal = Principal(viewer, uuid4(), 0)
    first = service.profile_posts(author, PageRequest(first=2), principal)
    extra = insert_post(conn, user_id=author)
    seed_author_post(session, post_id=extra, author_id=author)
    second = service.profile_posts(author, PageRequest(first=2, after=first.end_cursor), principal)
    third = service.profile_posts(author, PageRequest(first=2, after=second.end_cursor), principal)
    actual = [p.post_id for page in (first, second, third) for p in page.items]
    assert set(actual) == set(ids) and len(actual) == 5 and hidden not in actual
    conn.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:a, :b)"),
        {"a": author, "b": viewer},
    )
    blocked_service = ProfileQueryService(session, profiles=profiles)
    with pytest.raises(NotFoundError):
        blocked_service.profile(author, principal)
    with pytest.raises(NotFoundError):
        blocked_service.profile_posts(author, PageRequest(), principal)
    conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": author})
    with pytest.raises(NotFoundError):
        ProfileQueryService(session, profiles=profiles).profile(author, None)
