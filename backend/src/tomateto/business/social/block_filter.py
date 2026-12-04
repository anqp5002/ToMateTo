"""Điểm nối 6: bộ lọc chặn có cache theo request."""

from tomateto.dataaccess.social.block_repository import BlockRepository


class BlockFilter:
    def __init__(self, block_repository: BlockRepository, *, two_way: bool = True) -> None:
        self._repository = block_repository
        self._two_way = two_way
        self._cache: dict[int, frozenset[int]] = {}

    def for_viewer(self, viewer_id: int | None) -> frozenset[int]:
        if viewer_id is None:
            return frozenset()
        if viewer_id not in self._cache:
            self._cache[viewer_id] = frozenset(
                self._repository.list_blocked_user_ids(viewer_id, two_way=self._two_way)
            )
        return self._cache[viewer_id]

    def is_blocked(self, viewer_id: int | None, user_id: int) -> bool:
        return user_id in self.for_viewer(viewer_id)
