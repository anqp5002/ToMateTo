"""Compatibility export for DB tooling; runtime metadata has one canonical owner."""

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import app.domain.content  # noqa: E402, F401
import app.domain.identity  # noqa: E402, F401
import app.domain.social  # noqa: E402, F401
from app.domain.base import Base  # noqa: E402
from app.domain.identity import (  # noqa: E402, F401
    password_reset,
    revoked_token,
    user,
    user_device,
)
from app.domain.social import (  # noqa: E402, F401
    collection,
    collection_item,
    follow,
    like,
    notification,
    report,
    user_block,
)

metadata = Base.metadata

users = metadata.tables["users"]
password_resets = metadata.tables["password_resets"]
revoked_tokens = metadata.tables["revoked_tokens"]
user_devices = metadata.tables["user_devices"]
collections = metadata.tables["collections"]
collection_items = metadata.tables["collection_items"]
follows = metadata.tables["follows"]
likes = metadata.tables["likes"]
notifications = metadata.tables["notifications"]
reports = metadata.tables["reports"]
user_blocks = metadata.tables["user_blocks"]
dishes = metadata.tables["dishes"]
restaurants = metadata.tables["restaurants"]
media_assets = metadata.tables["media_assets"]
posts = metadata.tables["posts"]
post_images = metadata.tables["post_images"]
media_cleanup_jobs = metadata.tables["media_cleanup_jobs"]
