"""Standalone outbox relay worker entrypoint (`python -m tomateto.service_kit.run_relay`)."""

from __future__ import annotations

import argparse
import logging
import os
import re
from collections.abc import Callable, Sequence
from threading import Event as ThreadEvent
from typing import Any

from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.db import make_engine, resolve_database_url, session_factory
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import RedisStreamTransport, StreamTransport

_SAFE_SCHEMA = re.compile(r"^[a-z_][a-z0-9_]*$")
logger = logging.getLogger(__name__)


def build_schema_session_factory(
    *,
    database_url: str | None = None,
    schema: str | None = None,
) -> tuple[Engine, Callable[[], Session]]:
    """Build a SQLAlchemy engine and session factory optionally scoped to `schema`."""
    resolved = database_url or os.environ.get("DATABASE_URL") or resolve_database_url()
    engine = make_engine(resolved)
    if schema is not None:
        if not _SAFE_SCHEMA.match(schema):
            raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")

        @event.listens_for(engine, "connect")
        def _set_search_path(dbapi_connection: Any, _: Any) -> None:
            with dbapi_connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema}", public, pg_catalog')

    return engine, session_factory(engine)


def run_relay_once(
    sf: Callable[[], Session],
    transport: StreamTransport,
    *,
    batch_size: int = 100,
    clock: Clock | None = None,
) -> int:
    """Execute one poll-and-publish tick of `OutboxRelay`."""
    relay = OutboxRelay(sf, transport, batch_size=batch_size, clock=clock)
    return relay.run_once()


def run_relay(
    sf: Callable[[], Session],
    transport: StreamTransport,
    *,
    once: bool = False,
    batch_size: int = 100,
    poll_interval_s: float = 0.5,
    stop_event: ThreadEvent | None = None,
    clock: Clock | None = None,
) -> int:
    """Run either a single tick (`once=True`) or continuous relay loop."""
    relay = OutboxRelay(sf, transport, batch_size=batch_size, clock=clock)
    if once:
        return relay.run_once()
    relay.run_forever(poll_interval_s=poll_interval_s, stop_event=stop_event)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run standalone ToMateTo outbox relay.")
    parser.add_argument(
        "--schema",
        default=os.environ.get("SERVICE_SCHEMA") or None,
        help="Optional PostgreSQL schema for search_path (e.g. content, social).",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override database URL (defaults to DATABASE_URL / DATABASE_URL_TEST).",
    )
    parser.add_argument(
        "--redis-url",
        default=os.environ.get("REDIS_URL") or None,
        help="Redis URL for RedisStreamTransport.",
    )
    parser.add_argument("--batch-size", type=int, default=100, help="Rows relayed per tick.")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=0.5,
        help="Seconds to sleep when outbox is empty.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process a single batch and exit.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: StreamTransport | None = None,
    session_factory_override: Callable[[], Session] | None = None,
) -> int:
    """CLI entrypoint for `OutboxRelay`."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    engine: Engine | None = None
    owns_transport = transport is None
    active_transport = transport or RedisStreamTransport(args.redis_url)
    sf = session_factory_override
    if sf is None:
        engine, sf = build_schema_session_factory(
            database_url=args.database_url,
            schema=args.schema,
        )

    try:
        relayed = run_relay(
            sf,
            active_transport,
            once=args.once,
            batch_size=args.batch_size,
            poll_interval_s=args.poll_interval,
        )
        if args.once:
            logger.info("outbox_relay_tick relayed=%d", relayed)
    except KeyboardInterrupt:
        logger.info("outbox_relay_stopped")
    finally:
        if owns_transport and isinstance(active_transport, RedisStreamTransport):
            active_transport.close()
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
