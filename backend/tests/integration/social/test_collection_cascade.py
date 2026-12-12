"""TC-DB-1402: hành vi ràng buộc khoá ngoại của T14 `collections` và T15 `collection_items`.

Đối chiếu DDL 6.4-B:
- `fk_collections_user_id` (dòng 265): `ON DELETE RESTRICT` — không cho xoá cứng
  user khi vẫn còn bộ sưu tập (chính sách hệ thống là tắt `is_active = false`).
- `fk_collection_items_collection_id` (dòng 274): `ON DELETE CASCADE` — xoá bộ
  sưu tập sẽ xoá sạch các dòng `collection_items`, không để dòng mồ côi và không
  xoá bài viết gốc.
- `fk_collection_items_post_id` (dòng 275): `ON DELETE CASCADE` — xoá bài viết
  sẽ xoá sạch liên kết lưu trong `collection_items`.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.support.factories import insert_post, insert_user
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository


def test_tc_db_1402_delete_user_restricted_by_ddl_when_collections_exist(
    db_session: Session,
) -> None:
    """TC-DB-1402 (theo DDL 6.4-B): `fk_collections_user_id` là ON DELETE RESTRICT."""
    connection = db_session.connection()
    owner_id = insert_user(connection)
    author_id = insert_user(connection)
    post_id = insert_post(connection, user_id=author_id)

    repo = CollectionRepository(db_session)
    default_col = repo.create_default(owner_id)
    repo.add_item(default_col.id, post_id)
    db_session.flush()

    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": owner_id},
            )

    # Bộ sưu tập và item vẫn nguyên vẹn sau khi xoá user bị chặn.
    assert repo.find_by_id(default_col.id) is not None
    assert repo.count_items(default_col.id) == 1


def test_tc_db_1402_delete_collection_cascades_items_without_deleting_post(
    db_session: Session,
) -> None:
    """TC-DB-1402: xoá bộ sưu tập (T14) cascade sang `collection_items` (T15), không dòng mồ côi."""
    connection = db_session.connection()
    owner_id = insert_user(connection)
    author_id = insert_user(connection)
    post_id = insert_post(connection, user_id=author_id)

    repo = CollectionRepository(db_session)
    custom = repo.create(owner_id, "Quán bún")
    repo.add_item(custom.id, post_id)
    db_session.flush()

    repo.delete(custom.id)
    db_session.flush()

    orphan_items = db_session.scalar(
        text("SELECT count(*) FROM collection_items WHERE collection_id = :cid"),
        {"cid": custom.id},
    )
    post_exists = db_session.scalar(
        text("SELECT count(*) FROM posts WHERE id = :pid"),
        {"pid": post_id},
    )
    assert int(orphan_items or 0) == 0
    assert int(post_exists or 0) == 1


def test_tc_db_1402_delete_post_cascades_collection_items(db_session: Session) -> None:
    """TC-DB-1402: xoá bài viết cascade sang `collection_items`, giữ nguyên bộ sưu tập."""
    connection = db_session.connection()
    owner_id = insert_user(connection)
    author_id = insert_user(connection)
    post_id = insert_post(connection, user_id=author_id)

    repo = CollectionRepository(db_session)
    default_col = repo.create_default(owner_id)
    repo.add_item(default_col.id, post_id)
    db_session.flush()

    db_session.execute(text("DELETE FROM posts WHERE id = :pid"), {"pid": post_id})
    db_session.flush()

    assert repo.find_by_id(default_col.id) is not None
    assert repo.count_items(default_col.id) == 0
