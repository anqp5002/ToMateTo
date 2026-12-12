"""Project updates into Discovery with replay protection."""

from sqlalchemy.orm import Session

from tomateto.service_kit.events import Event, EventBus, handle_once
from tomateto.services.discovery.dataaccess.projections import project_event

PRODUCERS = {
    "PostCreated": "content",
    "PostUpdated": "content",
    "PostDeleted": "content",
    "UserRegistered": "identity",
    "UserProfileUpdated": "identity",
    "UserDeactivated": "identity",
    "UserBlocked": "social",
    "PostLiked": "social",
}


class _DiscoveryProjector:
    consumer_name = "discovery"

    def __call__(self, session: Session, event: Event) -> None:
        project_event(session, event)


_project_discovery = _DiscoveryProjector()


def consume_event(session: Session, event: Event) -> bool:
    if event.type not in PRODUCERS:
        return False
    if event.version != 1 or event.producer != PRODUCERS[event.type]:
        raise ValueError("Unexpected Discovery event contract.")
    return handle_once(session, event, _project_discovery)


def subscribe(bus: EventBus) -> None:
    def handler(session: Session, event: Event) -> None:
        consume_event(session, event)

    bus.subscribe(set(PRODUCERS), handler)
