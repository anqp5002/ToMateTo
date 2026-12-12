"""Giả thuyết O6: mặc định lọc chặn hai chiều theo từng request."""

from __future__ import annotations

import os
from typing import Any, cast
from weakref import WeakKeyDictionary

from sqlalchemy.orm import Session

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.social.business.block_cache import BlockCache
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.dataaccess.block_repository import BlockRepository

_filters: WeakKeyDictionary[RequestContext, BlockFilter] = WeakKeyDictionary()


def _resolve_block_cache(context: RequestContext) -> BlockCache | None:
    direct = getattr(context.scope, "block_cache", None)
    if direct is not None:
        return cast(BlockCache, direct)
    request = getattr(context, "request", None)
    app = getattr(request, "app", None) if request is not None else None
    state = getattr(app, "state", None) if app is not None else None
    cache = getattr(state, "social_block_cache", None) if state is not None else None
    return cast(BlockCache | None, cache)


def block_filter_for(context: RequestContext, *, two_way: bool | None = None) -> BlockFilter:
    if context not in _filters:
        enabled = os.environ.get("BLOCK_TWO_WAY", "true").strip().lower() in {"1", "true"}
        session = cast(Session, cast(Any, context.scope).session)
        _filters[context] = BlockFilter(
            BlockRepository(session),
            two_way=enabled if two_way is None else two_way,
            cache=_resolve_block_cache(context),
        )
    return _filters[context]
