"""Measurements against a live local HTTP server and a separate seeded PostgreSQL test DB."""

import json
import os
import platform
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import uvicorn
from db.scripts.benchmark_content import measure_feed, measure_upload, statistics
from db.seeds.seed_test_data import seed
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import dishes, posts, trending_post_snapshots, trending_runs
from tomateto.main import app
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository

from .test_cleanup_worker import worker_engine  # noqa: F401
from .test_content_api import Verifier


def test_nearest_rank_percentile() -> None:
    assert statistics([float(i) for i in range(1, 21)])["p95_ms"] == 19000


@pytest.mark.nfr
def test_content_nfr_over_live_http(
    worker_engine: Engine,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = seed(
        worker_engine,
        password=uuid4().hex,
        restaurant_kind="synthetic",
        reset=True,
        media_dir=tmp_path,
    )
    # The bulk seed bypasses PostCreated. Discovery joins the snapshot with
    # search_documents, so project the same posts before measuring HTTP.
    with Session(worker_engine) as session, session.begin():
        repo = ReadModelRepository(session)
        rows = session.execute(
            select(posts, dishes.c.name.label("dish_name")).join(
                dishes, dishes.c.id == posts.c.dish_id
            )
        ).mappings()
        for row in rows:
            repo.upsert_search_document(
                post_id=row["id"],
                author_id=row["user_id"],
                dish_id=row["dish_id"],
                dish_name=row["dish_name"],
                caption=row["caption"],
                tags=[],
                restaurant_id=row["restaurant_id"],
                restaurant_name=None,
                first_image_url=None,
                is_hidden=row["is_hidden"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
    now = datetime.now(UTC)
    with worker_engine.begin() as connection:
        run_id = connection.execute(
            trending_runs.insert()
            .values(
                window_start=now - timedelta(days=7),
                window_end=now,
                published_at=now,
                formula_version="nfr-fixture-not-production-formula",
            )
            .returning(trending_runs.c.id)
        ).scalar_one()
        ids = list(connection.scalars(select(posts.c.id)))
        connection.execute(
            trending_post_snapshots.insert(),
            [{"run_id": run_id, "post_id": pid, "score": pid} for pid in ids],
        )
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("OTP_PEPPER", "test-pepper")
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", worker_engine.url.render_as_string(hide_password=False))
    monkeypatch.setattr(
        "tomateto.bootstrap.graphql_runtime.build_identity_service", lambda *args: Verifier()
    )
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    address = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise AssertionError("Local HTTP server did not start")
            time.sleep(0.01)
        with httpx.Client(base_url=address, timeout=30, trust_env=False) as client:
            feed = measure_feed(client)
            upload = measure_upload(client, "test-a")
        with worker_engine.connect() as connection:
            postgres = connection.scalar(text("SHOW server_version"))
        result = {
            "observed_at_utc": datetime.now(UTC).isoformat(),
            "python": platform.python_version(),
            "postgres": postgres,
            "fixture": fixture,
            "feed": feed,
            "upload": upload,
            "identity": "test fixture for upload only; feed measured as Guest",
            "trending": "read snapshot fixture; does not measure Discovery scoring job",
            "release_ready": False,
        }
        output = Path(os.environ.get("CONTENT_NFR_OUTPUT", str(tmp_path / "S11_CONTENT_NFR.json")))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        assert feed["nfr01_feed_pass"]
        assert feed["nfr02_page_bounds_pass"]
        assert upload["nfr05_pass"]
        # Keep the strict Test Plan criterion; do not silently add a timing tolerance.
        assert feed["nfr02_deep_not_slower_observed"]
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        if thread.is_alive():
            raise AssertionError("Local HTTP server failed to stop")
