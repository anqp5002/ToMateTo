"""Idempotent event consumers updating Discovery read models."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.events import Event, EventBus, accept_projection_event, handle_once
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.dataaccess.taste_repository import SqlTasteRepository

DISCOVERY_CONSUMER = "discovery"
_PRODUCERS = {
    "PostCreated": "content",
    "PostUpdated": "content",
    "PostDeleted": "content",
    "UserProfileUpdated": "identity",
    "UserDeactivated": "identity",
    "UserBlocked": "social",
    "PostLiked": "social",
    "PostSaved": "social",
}
DISCOVERY_EVENT_TYPES = frozenset(_PRODUCERS)


def _check_contract(event: Event) -> None:
    if (
        event.type not in _PRODUCERS
        or event.version != 1
        or event.producer != _PRODUCERS[event.type]
    ):
        raise ValueError("Unexpected Discovery event contract.")


def _require_bool(data: Mapping[str, Any], key: str) -> bool:
    flag = data.get(key)
    if not isinstance(flag, bool):
        raise ValueError(f"Field {key} must be a boolean.")
    return flag


def _require_int(data: Mapping[str, Any], key: str) -> int:
    raw = data.get(key)
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Missing integer field: {key}")
    value = int(raw) if isinstance(raw, int) else int(str(raw).strip())
    if not 0 < value < 2**63:
        raise ValueError(f"Field {key} must be positive.")
    return value


def _require_str(data: Mapping[str, Any], key: str) -> str:
    raw = data.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Missing non-empty string field: {key}")
    return raw


def _optional_str(data: Mapping[str, Any], key: str) -> str | None:
    raw = data.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"Field {key} must be a string or null.")
    return raw


def _optional_float(data: Mapping[str, Any], key: str) -> float | None:
    raw = data.get(key)
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ValueError(f"Field {key} must be a number or null.")
    return float(raw)


def _parse_datetime(raw: object) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str):
        normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
        parsed = datetime.fromisoformat(normalized)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    raise ValueError("Missing valid timestamp.")


class DiscoveryEventConsumer:
    """Handle integration events idempotently via `processed_events`."""

    def __init__(
        self,
        *,
        on_user_blocked: Callable[[int, int, bool], None] | None = None,
    ) -> None:
        self._on_user_blocked = on_user_blocked

    def handle(self, session: Session, event: Event) -> bool:
        """Process `event` once for consumer `'discovery'`; return False on duplicate."""
        _check_contract(event)
        return handle_once(
            session,
            event,
            self._dispatch,
            consumer=DISCOVERY_CONSUMER,
        )

    def subscribe(self, bus: EventBus) -> None:
        """Subscribe to all Discovery-relevant event types on `bus`."""
        # A runner using our exact consumer key already wraps delivery in handle_once.
        if isinstance(bus, ConsumerRunner) and bus.consumer == DISCOVERY_CONSUMER:
            bus.subscribe(set(DISCOVERY_EVENT_TYPES), self._runner_handler)
        else:
            bus.subscribe(set(DISCOVERY_EVENT_TYPES), self._bus_handler)

    def _runner_handler(self, session: Session, event: Event) -> None:
        _check_contract(event)
        self._dispatch(session, event)

    def _bus_handler(self, session: Session, event: Event) -> None:
        self.handle(session, event)

    def _dispatch(self, session: Session, event: Event) -> None:
        repo = ReadModelRepository(session)
        data = event.data
        if event.type in {"PostCreated", "PostUpdated", "PostDeleted", "PostLiked", "PostSaved"}:
            post_id = _require_int(data, "postId")
            if not accept_projection_event(
                session,
                event,
                consumer=DISCOVERY_CONSUMER,
                resource=f"post:{post_id}",
                deleted=event.type == "PostDeleted",
            ):
                return
        if event.type in {"PostCreated", "PostUpdated"}:
            self._handle_post_upserted(repo, event, data)
            return
        if event.type == "PostDeleted":
            post_id = _require_int(data, "postId")
            repo.delete_post(post_id)
            self._purge_post_taste_if_present(session, post_id)
            return
        if event.type == "UserDeactivated":
            user_id = _require_int(data, "userId")
            self._purge_user_taste_if_present(session, user_id, event.occurred_at)
            return
        if event.type == "PostLiked":
            post_id = _require_int(data, "postId")
            liker_id = _require_int(data, "likerId")
            if _require_bool(data, "liked"):
                repo.record_engagement(post_id, liker_id, "LIKE", event.occurred_at)
            else:
                repo.remove_engagement(post_id, liker_id, "LIKE")
            return
        if event.type == "PostSaved":
            post_id = _require_int(data, "postId")
            saver_id = _require_int(data, "saverId")
            if _require_bool(data, "saved"):
                repo.record_engagement(post_id, saver_id, "SAVE", event.occurred_at)
            else:
                repo.remove_engagement(post_id, saver_id, "SAVE")
            return
        if event.type == "UserProfileUpdated":
            _require_int(data, "userId")
            return
        if event.type == "UserBlocked":
            blocker_id = _require_int(data, "blockerId")
            blocked_id = _require_int(data, "blockedId")
            blocked = _require_bool(data, "blocked")
            if self._on_user_blocked is not None:
                self._on_user_blocked(blocker_id, blocked_id, blocked)
            return
        raise ValueError(f"Unsupported Discovery event type: {event.type}")

    @staticmethod
    def _handle_post_upserted(
        repo: ReadModelRepository, event: Event, data: Mapping[str, Any]
    ) -> None:
        post_id = _require_int(data, "postId")
        author_id = _require_int(data, "authorId")
        dish_id = _require_int(data, "dishId")
        dish_name = _require_str(data, "dishName")
        caption = _optional_str(data, "caption")
        raw_tags = data.get("tags", [])
        if not isinstance(raw_tags, list) or not all(isinstance(tag, str) for tag in raw_tags):
            raise ValueError("Field tags must be a list of strings.")
        first_image_url = _optional_str(data, "firstImageUrl")
        is_hidden = _require_bool(data, "isHidden")
        created_at = _parse_datetime(data.get("createdAt"))

        restaurant_id: int | None = None
        restaurant_name: str | None = None
        restaurant_raw = data.get("restaurant")
        if restaurant_raw is not None:
            if not isinstance(restaurant_raw, Mapping):
                raise ValueError("Field restaurant must be an object or null.")
            restaurant_id = _require_int(restaurant_raw, "id")
            restaurant_name = _require_str(restaurant_raw, "name")
            address = _optional_str(restaurant_raw, "address")
            latitude = _optional_float(restaurant_raw, "latitude")
            longitude = _optional_float(restaurant_raw, "longitude")
            repo.upsert_restaurant(
                restaurant_id,
                restaurant_name,
                address,
                latitude,
                longitude,
                updated_at=event.occurred_at,
            )

        repo.upsert_dish(dish_id, dish_name, updated_at=event.occurred_at)
        repo.upsert_search_document(
            post_id=post_id,
            author_id=author_id,
            dish_id=dish_id,
            dish_name=dish_name,
            caption=caption,
            tags=list(raw_tags),
            restaurant_id=restaurant_id,
            restaurant_name=restaurant_name,
            first_image_url=first_image_url,
            is_hidden=is_hidden,
            created_at=created_at,
            updated_at=event.occurred_at,
        )

    @staticmethod
    def _has_taste_tables(session: Session) -> bool:
        from sqlalchemy import text

        return session.execute(text("SELECT to_regclass('taste_profile')")).scalar_one() is not None

    @classmethod
    def _purge_post_taste_if_present(cls, session: Session, post_id: int) -> None:
        if cls._has_taste_tables(session):
            SqlTasteRepository(session).delete_post_taste_data(post_id)

    @classmethod
    def _purge_user_taste_if_present(
        cls, session: Session, user_id: int, occurred_at: datetime
    ) -> None:
        if cls._has_taste_tables(session):
            SqlTasteRepository(session).delete_user_data(user_id, occurred_at)


def consume_event(
    session: Session,
    event: Event,
    *,
    on_user_blocked: Callable[[int, int, bool], None] | None = None,
) -> bool:
    """Convenience helper to handle a single Discovery event idempotently."""
    return DiscoveryEventConsumer(on_user_blocked=on_user_blocked).handle(session, event)


def register_consumers(
    bus: EventBus,
    *,
    on_user_blocked: Callable[[int, int, bool], None] | None = None,
) -> DiscoveryEventConsumer:
    """Register Discovery event handlers onto `bus`."""
    consumer = DiscoveryEventConsumer(on_user_blocked=on_user_blocked)
    consumer.subscribe(bus)
    return consumer
