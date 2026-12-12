"""Điểm nối 6: bộ lọc chặn có cache theo request và cache dùng chung (`BlockCache`)."""

from __future__ import annotations

from tomateto.services.social.business.block_cache import BlockCache
from tomateto.services.social.dataaccess.block_repository import BlockRepository


class BlockFilter:
    """Two-way block filter with per-request memoization and optional shared `BlockCache`."""

    def __init__(
        self,
        block_repository: BlockRepository,
        *,
        two_way: bool = True,
        cache: BlockCache | None = None,
    ) -> None:
        self._repository = block_repository
        self._two_way = two_way
        self._shared_cache = cache
        self._cache: dict[int, frozenset[int]] = {}

    def for_viewer(self, viewer_id: int | None) -> frozenset[int]:
        if viewer_id is None:
            return frozenset()
        if viewer_id not in self._cache:
            if self._two_way and self._shared_cache is not None:
                cached = self._shared_cache.get(viewer_id)
                if cached is not None:
                    self._cache[viewer_id] = frozenset(cached)
                    return self._cache[viewer_id]
            ids = self._repository.list_blocked_user_ids(viewer_id, two_way=self._two_way)
            if self._two_way and self._shared_cache is not None:
                self._shared_cache.set(viewer_id, ids)
            self._cache[viewer_id] = frozenset(ids)
        return self._cache[viewer_id]

    def is_blocked(self, viewer_id: int | None, user_id: int) -> bool:
        return user_id in self.for_viewer(viewer_id)
