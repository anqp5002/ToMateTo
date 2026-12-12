from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user
from tomateto.business.social.profile_query_service import ProfileQueryService
from tomateto.domain.value.principal import Principal
from tomateto.service_kit.domain_errors import NotFoundError
from tomateto.service_kit.legacy_pagination import PageRequest


def test_tc_be_1401_profile_allowlist(db_session: Session) -> None:
    conn = db_session.connection()
    user = insert_user(conn, display_name="Name")
    conn.execute(
        text("UPDATE users SET bio='Bio', public_profile_fields='{}' WHERE id=:id"), {"id": user}
    )
    service = ProfileQueryService(db_session)
    guest = service.profile(user, None)
    assert guest.visible_fields == [] and guest.bio is None and guest.display_name is None
    owner = service.profile(user, Principal(user, uuid4(), 0))
    assert owner.display_name == "Name" and owner.bio == "Bio"


def test_tc_be_1402_and_1403_visibility_and_pagination(db_session: Session) -> None:
    conn = db_session.connection()
    author = insert_user(conn)
    viewer = insert_user(conn)
    ids = [insert_post(conn, user_id=author) for _ in range(5)]
    hidden = insert_post(conn, user_id=author, is_hidden=True)
    service = ProfileQueryService(db_session)
    principal = Principal(viewer, uuid4(), 0)
    first = service.profile_posts(author, PageRequest(first=2), principal)
    insert_post(conn, user_id=author)
    second = service.profile_posts(author, PageRequest(first=2, after=first.end_cursor), principal)
    third = service.profile_posts(author, PageRequest(first=2, after=second.end_cursor), principal)
    actual = [p.post_id for page in (first, second, third) for p in page.items]
    assert set(actual) == set(ids) and len(actual) == 5 and hidden not in actual
    conn.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:a, :b)"),
        {"a": author, "b": viewer},
    )
    blocked_service = ProfileQueryService(db_session)
    with pytest.raises(NotFoundError):
        blocked_service.profile(author, principal)
    with pytest.raises(NotFoundError):
        blocked_service.profile_posts(author, PageRequest(), principal)
    conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": author})
    with pytest.raises(NotFoundError):
        ProfileQueryService(db_session).profile(author, None)
