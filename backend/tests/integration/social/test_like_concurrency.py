"""TC-DB-1302: `LikeRepository.set_state` chạy song song hai kết nối thật trên PostgreSQL.

Dùng `db_engine` để mở hai kết nối độc lập tự commit đồng thời cho cùng cặp
`(user_id, post_id)`, sau đó dọn sạch dữ liệu đã commit.
"""

from __future__ import annotations

import threading

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.support.factories import insert_dish, insert_post, insert_user
from tomateto.services.social.dataaccess.like_repository import LikeRepository


def test_tc_db_1302_concurrent_set_state_single_row_no_lock_error(db_engine: Engine) -> None:
    """TC-DB-1302: hai kết nối cùng like một bài song song → đúng 1 dòng, không lỗi khoá."""
    with db_engine.begin() as setup_conn:
        author_id = insert_user(setup_conn)
        liker_id = insert_user(setup_conn)
        dish_id = insert_dish(setup_conn)
        post_id = insert_post(setup_conn, user_id=author_id, dish_id=dish_id)

    barrier = threading.Barrier(2)
    results: list[bool] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def _worker() -> None:
        session = Session(bind=db_engine)
        try:
            repository = LikeRepository(session)
            barrier.wait(timeout=5.0)
            changed = repository.set_state(liker_id, post_id, True)
            session.commit()
            with lock:
                results.append(changed)
        except BaseException as exc:  # noqa: BLE001
            session.rollback()
            with lock:
                errors.append(exc)
        finally:
            session.close()

    try:
        threads = [threading.Thread(target=_worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)

        assert all(not thread.is_alive() for thread in threads)
        assert errors == []
        assert len(results) == 2
        assert results.count(True) == 1
        assert results.count(False) == 1

        with db_engine.connect() as verify_conn:
            row_count = verify_conn.scalar(
                text("SELECT count(*) FROM likes WHERE user_id = :u AND post_id = :p"),
                {"u": liker_id, "p": post_id},
            )
            assert int(row_count or 0) == 1
    finally:
        with db_engine.begin() as cleanup_conn:
            cleanup_conn.execute(
                text("DELETE FROM likes WHERE post_id = :p"),
                {"p": post_id},
            )
            cleanup_conn.execute(
                text("DELETE FROM posts WHERE id = :p"),
                {"p": post_id},
            )
            cleanup_conn.execute(
                text("DELETE FROM dishes WHERE id = :d"),
                {"d": dish_id},
            )
            cleanup_conn.execute(
                text("DELETE FROM users WHERE id IN (:u1, :u2)"),
                {"u1": author_id, "u2": liker_id},
            )
