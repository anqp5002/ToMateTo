"""Content event consumers."""

from tomateto.services.content.consumers.profile_media_grants import (
    CONSUMER_NAME,
    handle_user_profile_updated,
    register_consumers,
)

__all__ = ["CONSUMER_NAME", "handle_user_profile_updated", "register_consumers"]
