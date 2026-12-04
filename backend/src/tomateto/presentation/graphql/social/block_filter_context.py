"""Giả thuyết O6: mặc định lọc chặn hai chiều theo từng request."""

import os
from weakref import WeakKeyDictionary

from tomateto.business.social.block_filter import BlockFilter
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.presentation.graphql.context import RequestContext

_filters: WeakKeyDictionary[RequestContext, BlockFilter] = WeakKeyDictionary()


def block_filter_for(context: RequestContext, *, two_way: bool | None = None) -> BlockFilter:
    if context not in _filters:
        enabled = os.environ.get("BLOCK_TWO_WAY", "true").strip().lower() in {"1", "true"}
        session = context.scope.session  # type: ignore[attr-defined]
        _filters[context] = BlockFilter(
            BlockRepository(session), two_way=enabled if two_way is None else two_way
        )
    return _filters[context]
