"""End-to-end 5-schema demo seed and backup/restore rehearsal script (< 10 min, C-Duc1)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Final

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import URL, make_url

from db.connection import database_url
from db.scripts.backup_restore_schema import SERVICE_SCHEMAS, backup_schema, restore_schema
from db.seeds.seed_demo_cluster import seed_demo_cluster

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
DB_DIR: Final[Path] = REPO_ROOT / "db"
MIGRATIONS_DIR: Final[Path] = DB_DIR / "migrations"
ROLES_SQL_PATH: Final[Path] = DB_DIR / "roles.sql"


def _to_libpq_url(url: URL) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _create_rehearsal_db(base_url: URL, db_name: str) -> str:
    admin_url = base_url.set(database="postgres")
    with psycopg.connect(_to_libpq_url(admin_url), autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {db}").format(db=sql.Identifier(db_name)))
        conn.execute(sql.SQL("CREATE DATABASE {db}").format(db=sql.Identifier(db_name)))
    return base_url.set(database=db_name).render_as_string(hide_password=False)


def _drop_rehearsal_db(base_url: URL, db_name: str) -> None:
    admin_url = base_url.set(database="postgres")
    with psycopg.connect(_to_libpq_url(admin_url), autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {db}").format(db=sql.Identifier(db_name)))


def _apply_roles_and_extensions(target_url: str) -> None:
    roles_sql = ROLES_SQL_PATH.read_text(encoding="utf-8")
    libpq_url = _to_libpq_url(make_url(target_url))
    with psycopg.connect(libpq_url) as conn:
        with conn.transaction():
            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
            conn.execute("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public")
            conn.execute(roles_sql)


def _run_service_migrations(target_url: str) -> None:
    for service in SERVICE_SCHEMAS:
        svc_dir = MIGRATIONS_DIR / service
        cfg = Config(str(svc_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(svc_dir))
        cfg.set_main_option("sqlalchemy.url", target_url)
        command.upgrade(cfg, "head")


def _probe_content_sequence(conn: psycopg.Connection) -> int:
    max_row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM content.dishes").fetchone()
    max_id = int(max_row[0]) if max_row is not None else 0
    probe_name = f"__rehearsal_probe_{uuid.uuid4().hex[:8]}"
    conn.execute("SAVEPOINT rehearsal_probe")
    try:
        inserted = conn.execute(
            "INSERT INTO content.dishes (name, name_normalized, is_seed) "
            "VALUES (%s, %s, false) RETURNING id",
            (probe_name, probe_name),
        ).fetchone()
        if inserted is None:
            raise RuntimeError("Probe INSERT into content.dishes did not return an id")
        new_id = int(inserted[0])
        if new_id <= max_id:
            raise RuntimeError(
                f"Sequence collision risk on content.dishes: new_id={new_id} <= max_id={max_id}"
            )
        return new_id
    finally:
        conn.execute("ROLLBACK TO SAVEPOINT rehearsal_probe")
        conn.execute("RELEASE SAVEPOINT rehearsal_probe")


def _collect_content_counts(conn: psycopg.Connection, tables: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in tables:
        row = conn.execute(
            sql.SQL("SELECT count(*) FROM {tbl}").format(tbl=sql.Identifier("content", table))
        ).fetchone()
        counts[table] = int(row[0]) if row is not None else 0
    return counts


def run_rehearsal(
    base_admin_url: str,
    *,
    work_dir: Path,
    max_seconds: float = 600.0,
) -> dict[str, Any]:
    """Run full 5-schema roles, migrations, seed, backup, and content restore rehearsal."""
    base_url = make_url(base_admin_url)
    if base_url.drivername != "postgresql+psycopg":
        raise ValueError("Use postgresql+psycopg (sync Psycopg 3)")

    work_dir.mkdir(parents=True, exist_ok=True)
    db_name = f"tomateto_rehearsal_{uuid.uuid4().hex[:10]}_test"
    t_total_start = time.perf_counter()
    target_url = _create_rehearsal_db(base_url, db_name)

    try:
        t0 = time.perf_counter()
        _apply_roles_and_extensions(target_url)
        roles_s = round(time.perf_counter() - t0, 4)

        t0 = time.perf_counter()
        _run_service_migrations(target_url)
        migrate_s = round(time.perf_counter() - t0, 4)

        t0 = time.perf_counter()
        seed_counts = seed_demo_cluster(
            target_url,
            reset=False,
            media_root=work_dir / "media",
        )
        libpq_target = _to_libpq_url(make_url(target_url))
        with psycopg.connect(libpq_target) as conn:
            with conn.transaction():
                seed_probe_id = _probe_content_sequence(conn)
        seed_s = round(time.perf_counter() - t0, 4)

        t0 = time.perf_counter()
        backup_summaries: dict[str, Any] = {}
        for schema in SERVICE_SCHEMAS:
            backup_path = work_dir / f"{schema}.json"
            backup_summaries[schema] = backup_schema(target_url, schema, backup_path)
        backup_s = round(time.perf_counter() - t0, 4)

        sentinel_id = uuid.uuid4()
        with psycopg.connect(libpq_target) as conn:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO social.outbox (id, type, version, producer, data) "
                    "VALUES (%s, %s, 1, 'social', %s::jsonb)",
                    (
                        sentinel_id,
                        "RehearsalSentinel",
                        json.dumps({"rehearsalDb": db_name}),
                    ),
                )
                conn.execute("DELETE FROM content.post_images")
                conn.execute("DELETE FROM content.post_tags")
                conn.execute("DELETE FROM content.posts")

        t0 = time.perf_counter()
        restore_summary = restore_schema(target_url, "content", work_dir / "content.json")
        restore_s = round(time.perf_counter() - t0, 4)

        expected_content_counts: dict[str, int] = backup_summaries["content"]["row_counts"]
        with psycopg.connect(libpq_target) as conn:
            with conn.transaction():
                actual_content_counts = _collect_content_counts(
                    conn, list(expected_content_counts.keys())
                )
                if actual_content_counts != expected_content_counts:
                    raise RuntimeError(
                        "Restored content row counts do not match backup: "
                        f"actual={actual_content_counts}, expected={expected_content_counts}"
                    )
                restore_probe_id = _probe_content_sequence(conn)
                sentinel_row = conn.execute(
                    "SELECT type, producer FROM social.outbox WHERE id = %s",
                    (sentinel_id,),
                ).fetchone()
                if sentinel_row is None or sentinel_row[0] != "RehearsalSentinel":
                    raise RuntimeError(
                        "Sentinel row in social.outbox was lost or altered during content restore"
                    )

        total_s = round(time.perf_counter() - t_total_start, 4)
        if total_s >= max_seconds:
            raise RuntimeError(f"Rehearsal exceeded max_seconds={max_seconds}: total_s={total_s}")

        return {
            "status": "ok",
            "database": db_name,
            "max_seconds": max_seconds,
            "timings": {
                "roles_s": roles_s,
                "migrate_s": migrate_s,
                "seed_s": seed_s,
                "backup_s": backup_s,
                "restore_s": restore_s,
                "total_s": total_s,
            },
            "seed_probe_dish_id": seed_probe_id,
            "restore_probe_dish_id": restore_probe_id,
            "sentinel_id": str(sentinel_id),
            "sentinel_preserved": True,
            "seed_counts": seed_counts,
            "content_backup_counts": expected_content_counts,
            "content_restored_counts": restore_summary["row_counts"],
        }
    finally:
        _drop_rehearsal_db(base_url, db_name)


def main() -> None:
    """CLI entrypoint for the 5-schema backup/restore rehearsal."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="Base PostgreSQL URL (postgresql+psycopg://...). Defaults to DATABASE_URL.",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Directory for backup JSON files and demo media fixtures. Uses a temp dir if omitted.",
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=600.0,
        help="Maximum allowed total rehearsal duration in seconds (default: 600.0).",
    )
    args = parser.parse_args()
    base_url = args.database_url or database_url()

    try:
        if args.work_dir is not None:
            result = run_rehearsal(base_url, work_dir=args.work_dir, max_seconds=args.max_seconds)
        else:
            with tempfile.TemporaryDirectory(prefix="tomateto_rehearsal_") as tmp_dir:
                result = run_rehearsal(
                    base_url, work_dir=Path(tmp_dir), max_seconds=args.max_seconds
                )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:
        error_payload = {"status": "error", "error": str(exc)}
        print(json.dumps(error_payload, ensure_ascii=False, indent=2), file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
