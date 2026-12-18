"""Standalone stream consumer runner (`python -m tomateto.service_kit.run_consumers`)."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Callable, Sequence
from threading import Event as ThreadEvent
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.events import EventBus
from tomateto.service_kit.run_relay import build_schema_session_factory
from tomateto.service_kit.stream import RedisStreamTransport, StreamTransport

SERVICES: tuple[str, ...] = ("identity", "content", "social", "notification", "discovery")
logger = logging.getLogger(__name__)


def register_service_consumers(
    service_name: str,
    bus: EventBus,
    *,
    block_cache: Any = None,
    on_user_blocked: Callable[[int, int, bool], None] | None = None,
) -> None:
    """Register all event handlers owned by `service_name` onto `bus`."""
    if service_name == "content":
        from tomateto.services.content.consumers import register_consumers as register_content

        register_content(bus)
        return

    if service_name == "discovery":
        from tomateto.services.discovery.consumers import register_consumers as register_discovery

        register_discovery(bus, on_user_blocked=on_user_blocked)
        return

    if service_name == "notification":
        from tomateto.services.notification.consumers.post_liked import (
            register_notification_consumers,
        )

        register_notification_consumers(bus)
        return

    if service_name == "social":
        from tomateto.services.social.business.block_cache import InMemoryBlockCache
        from tomateto.services.social.consumers.author_posts import register_author_post_consumers
        from tomateto.services.social.consumers.block_events import register_block_consumers

        register_author_post_consumers(bus)
        active_cache = block_cache if block_cache is not None else InMemoryBlockCache()
        register_block_consumers(bus, active_cache)
        return

    if service_name == "identity":
        return

    raise ValueError(f"Unknown service name: {service_name!r}")


def build_consumer_runner(
    service_name: str,
    sf: Callable[[], Session],
    transport: StreamTransport,
    *,
    group: str | None = None,
    consumer_name: str | None = None,
    batch_size: int = 50,
    block_ms: int = 0,
    block_cache: Any = None,
    on_user_blocked: Callable[[int, int, bool], None] | None = None,
) -> ConsumerRunner:
    """Create a `ConsumerRunner` and subscribe `service_name`'s handlers."""
    runner = ConsumerRunner(
        consumer=f"{service_name}:runner",
        session_factory=sf,
        transport=transport,
        group=group or service_name,
        consumer_name=consumer_name or f"{service_name}-1",
        batch_size=batch_size,
        block_ms=block_ms,
    )
    register_service_consumers(
        service_name,
        runner,
        block_cache=block_cache,
        on_user_blocked=on_user_blocked,
    )
    return runner


def run_consumers_once(
    service_name: str,
    sf: Callable[[], Session],
    transport: StreamTransport,
    *,
    group: str | None = None,
    consumer_name: str | None = None,
    batch_size: int = 50,
    block_cache: Any = None,
    on_user_blocked: Callable[[int, int, bool], None] | None = None,
) -> int:
    """Execute one poll-and-process tick for `service_name`'s `ConsumerRunner`."""
    runner = build_consumer_runner(
        service_name,
        sf,
        transport,
        group=group,
        consumer_name=consumer_name,
        batch_size=batch_size,
        block_ms=0,
        block_cache=block_cache,
        on_user_blocked=on_user_blocked,
    )
    return runner.run_once()


def _resolve_social_block_cache(redis_url: str | None) -> Any:
    if redis_url:
        import redis

        from tomateto.services.social.business.block_cache import RedisBlockCache

        return RedisBlockCache(redis.Redis.from_url(redis_url, decode_responses=True))
    from tomateto.services.social.business.block_cache import InMemoryBlockCache

    return InMemoryBlockCache()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run standalone ToMateTo stream consumers.")
    parser.add_argument(
        "--service",
        choices=SERVICES,
        default=os.environ.get("SERVICE_NAME") or None,
        required=os.environ.get("SERVICE_NAME") not in SERVICES,
        help="Target service whose consumers should run.",
    )
    parser.add_argument(
        "--schema",
        default=os.environ.get("SERVICE_SCHEMA") or None,
        help="Optional PostgreSQL schema for search_path (defaults to --service).",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override database URL (defaults to DATABASE_URL / DATABASE_URL_TEST).",
    )
    parser.add_argument(
        "--redis-url",
        default=os.environ.get("REDIS_URL") or None,
        help="Redis URL for RedisStreamTransport and optional social block cache.",
    )
    parser.add_argument("--group", default=None, help="Redis consumer group name.")
    parser.add_argument("--consumer-name", default=None, help="Redis consumer instance name.")
    parser.add_argument("--batch-size", type=int, default=50, help="Messages read per tick.")
    parser.add_argument("--block-ms", type=int, default=0, help="XREADGROUP block timeout (ms).")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=0.2,
        help="Seconds to sleep when idle and block_ms == 0.",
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
    block_cache: Any = None,
    stop_event: ThreadEvent | None = None,
) -> int:
    """CLI entrypoint for `ConsumerRunner`."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    service_name = str(args.service)
    schema = args.schema or service_name

    engine: Engine | None = None
    owns_transport = transport is None
    active_transport = transport or RedisStreamTransport(args.redis_url)
    sf = session_factory_override
    if sf is None:
        engine, sf = build_schema_session_factory(
            database_url=args.database_url,
            schema=schema,
        )

    resolved_cache = block_cache
    if resolved_cache is None and service_name == "social":
        resolved_cache = _resolve_social_block_cache(args.redis_url)

    try:
        runner = build_consumer_runner(
            service_name,
            sf,
            active_transport,
            group=args.group,
            consumer_name=args.consumer_name,
            batch_size=args.batch_size,
            block_ms=0 if args.once else args.block_ms,
            block_cache=resolved_cache,
        )
        if args.once:
            processed = runner.run_once()
            logger.info("consumer_tick service=%s processed=%d", service_name, processed)
        else:
            runner.run_forever(poll_interval_s=args.poll_interval, stop_event=stop_event)
    except KeyboardInterrupt:
        logger.info("consumer_runner_stopped service=%s", service_name)
    finally:
        if owns_transport and isinstance(active_transport, RedisStreamTransport):
            active_transport.close()
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
