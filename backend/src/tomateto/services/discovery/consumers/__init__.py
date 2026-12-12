"""Discovery event consumers."""

from tomateto.services.discovery.consumers.handlers import (
    DISCOVERY_EVENT_TYPES,
    DiscoveryEventConsumer,
    consume_event,
    register_consumers,
)

__all__ = [
    "DISCOVERY_EVENT_TYPES",
    "DiscoveryEventConsumer",
    "consume_event",
    "register_consumers",
]
