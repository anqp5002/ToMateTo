"""Idempotent consumer invalidating `BlockCache` on `UserBlocked` events."""

from __future__ import annotations

from typing import Final

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, Handler, handle_once
from tomateto.services.social.business.block_cache import BlockCache

SOCIAL_BLOCK_CONSUMER: Final[str] = "social:blocks"


def make_user_blocked_handler(cache: BlockCache) -> Handler:
    """Create a `Handler` that invalidates cached blocks for both sides of `UserBlocked`."""

    def _apply(session: Session, event: Event) -> None:
        _ = session
        blocker_id = int(event.data["blockerId"])
        blocked_id = int(event.data["blockedId"])
        cache.invalidate_pair(blocker_id, blocked_id)

    def _handler(session: Session, event: Event) -> None:
        if event.type != "UserBlocked":
            return
        handle_once(session, event, _apply, consumer=SOCIAL_BLOCK_CONSUMER)

    return _handler


def register_block_consumers(bus: EventBus, cache: BlockCache) -> None:
    """Subscribe `UserBlocked` cache invalidation onto `bus`."""
    bus.subscribe({"UserBlocked"}, make_user_blocked_handler(cache))
