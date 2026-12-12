import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from db.scripts.reconcile_media import inventory
from db.testing import _alembic_config, asset_record
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import media_assets, media_cleanup_jobs, users
from tomateto.services.content.business.cleanup_worker import LOCK_KEY, MediaCleanupWorker
from tomateto.services.content.dataaccess.media_upload_repo import MediaUploadRepository

from .test_content_api import FrozenClock


@pytest.fixture
def worker_engine(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    name = "tomateto_cleanup_" + uuid4().hex + "_test"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    isolated = create_engine(engine.url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        isolated_url = isolated.url.render_as_string(hide_password=False)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        command.upgrade(_alembic_config(isolated_url), "head")
        with isolated.begin() as connection:
            connection.execute(
                users.insert().values(
                    id=1,
                    email="a@example.invalid",
                    email_normalized="a@example.invalid",
                    display_name="A",
                    password_hash="fixture",  # noqa: S106
                )
            )
        yield isolated
    finally:
        isolated.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()


class StorageSpy:
    def __init__(self, engine: Engine, *, fail: bool = False) -> None:
        self.engine, self.fail = engine, fail
        self.calls: list[str] = []

    def store(self, key: str, content: bytes) -> None:
        raise NotImplementedError

    def remove(self, key: str) -> None:
        with self.engine.connect() as connection:
            # Observer excludes its own query; provider must not run under another open tx.
            assert (
                connection.scalar(
                    text("""SELECT count(*) FROM pg_stat_activity
              WHERE datname=current_database() AND pid<>pg_backend_pid() AND xact_start IS NOT NULL
            """)
                )
                == 0
            )
        self.calls.append(key)
        if self.fail:
            raise OSError("fixture provider secret must not be persisted")


def test_expiry_grace_and_post_commit_observation(worker_engine: Engine) -> None:
    now = FrozenClock().now()
    expired = asset_record()
    recent = asset_record()
    attached = asset_record(state="ATTACHED", consumed_at=now)
    with worker_engine.begin() as connection:
        connection.execute(
            media_assets.insert(),
            [
                {
                    **asdict(expired),
                    "created_at": now - timedelta(days=2),
                    "expires_at": now - timedelta(hours=2),
                },
                {
                    **asdict(recent),
                    "created_at": now - timedelta(days=2),
                    "expires_at": now - timedelta(minutes=59),
                },
                asdict(attached),
            ],
        )
    spy = StorageSpy(worker_engine)
    observed: list[bool] = []

    def after_commit() -> None:
        with worker_engine.connect() as connection:
            states: dict[UUID, str] = {
                row[0]: row[1]
                for row in connection.execute(select(media_assets.c.id, media_assets.c.state)).all()
            }
            assert states[expired.id] == "DELETE_PENDING"
            assert states[recent.id] == "PENDING"
            assert states[attached.id] == "ATTACHED"
            assert connection.scalar(select(func.count()).select_from(media_cleanup_jobs)) == 1
        assert not spy.calls
        observed.append(True)

    worker = MediaCleanupWorker(worker_engine, spy)
    assert worker.run(now, after_enqueue=after_commit) == 1
    assert observed == [True]
    with worker_engine.connect() as connection:
        assert (
            connection.scalar(select(media_assets.c.state).where(media_assets.c.id == expired.id))
            == "DELETED"
        )
    assert worker.run(now) == 0


def test_cleanup_retry_is_sanitized_and_completes(worker_engine: Engine) -> None:
    now = FrozenClock().now()
    asset = asset_record()
    with worker_engine.begin() as connection:
        connection.execute(
            media_assets.insert().values(
                **{
                    **asdict(asset),
                    "created_at": now - timedelta(days=2),
                    "expires_at": now - timedelta(hours=2),
                }
            )
        )
    storage = StorageSpy(worker_engine, fail=True)
    worker = MediaCleanupWorker(worker_engine, storage)
    assert worker.run(now) == 0
    with worker_engine.connect() as connection:
        job = connection.execute(select(media_cleanup_jobs)).mappings().one()
        assert job["attempts"] == 1
        assert job["last_error_code"] == "MEDIA_DELETE_FAILED"
        assert job["next_attempt_at"] == now + timedelta(minutes=10)
    storage.fail = False
    assert worker.run(now + timedelta(minutes=9)) == 0
    assert worker.run(now + timedelta(minutes=10)) == 1


def test_duplicate_worker_skips_when_advisory_lock_is_held(worker_engine: Engine) -> None:
    storage = StorageSpy(worker_engine)
    with worker_engine.connect() as connection:
        assert connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY})
        connection.commit()
        try:
            assert MediaCleanupWorker(worker_engine, storage).run(FrozenClock().now()) == 0
            assert not storage.calls
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
            connection.commit()


def test_sweep_rechecks_after_attaching_transaction_commits(worker_engine: Engine) -> None:
    now = FrozenClock().now()
    asset = asset_record()
    expiry = now - timedelta(hours=2)
    with worker_engine.begin() as connection:
        connection.execute(
            media_assets.insert().values(
                **{**asdict(asset), "created_at": now - timedelta(days=2), "expires_at": expiry}
            )
        )
    attaching = Session(worker_engine)
    pool = ThreadPoolExecutor(max_workers=1)
    spy = StorageSpy(worker_engine)
    try:
        MediaUploadRepository(attaching).consume(asset.id, 1, "POST", expiry - timedelta(minutes=1))
        future = pool.submit(MediaCleanupWorker(worker_engine, spy).run, now)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with worker_engine.connect() as connection:
                waiting = connection.scalar(
                    text("""SELECT EXISTS(SELECT 1 FROM pg_stat_activity
                  WHERE datname=current_database() AND wait_event_type='Lock'
                  AND query ILIKE '%media_assets%')""")
                )
            if waiting:
                break
            time.sleep(0.02)
        else:
            raise AssertionError("Sweep never waited on the attaching transaction")
        attaching.commit()
        assert future.result(timeout=5) == 0
        assert not spy.calls
        with worker_engine.connect() as connection:
            assert (
                connection.scalar(select(media_assets.c.state).where(media_assets.c.id == asset.id))
                == "ATTACHED"
            )
            assert connection.scalar(select(func.count()).select_from(media_cleanup_jobs)) == 0
    finally:
        attaching.rollback()
        attaching.close()
        pool.shutdown(wait=True)


def test_reconciliation_reports_old_unregistered_files_without_deleting(
    worker_engine: Engine, tmp_path: Path
) -> None:
    for name in ("known.jpg", "unregistered.jpg", "recent.jpg"):
        (tmp_path / name).write_bytes(b"fixture")
    old = time.time() - 7200
    for name in ("known.jpg", "unregistered.jpg"):
        os.utime(tmp_path / name, (old, old))
    asset = asset_record()
    with worker_engine.begin() as connection:
        connection.execute(
            media_assets.insert().values(**{**asdict(asset), "storage_key": "known.jpg"})
        )
    assert inventory(worker_engine, tmp_path) == ["unregistered.jpg"]
    assert len(list(tmp_path.iterdir())) == 3
    with worker_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(media_assets)) == 1
