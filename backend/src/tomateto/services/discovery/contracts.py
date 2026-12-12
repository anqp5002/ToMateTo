"""Cross-service integration Protocols declared by the Discovery service."""

from __future__ import annotations

from typing import Protocol

from tomateto.service_kit.common_types import Post


class SearchPostCards(Protocol):
    """Batch loader building GraphQL `Post` cards from the Content/Social projection."""

    def build_search_cards(
        self,
        post_ids: list[int],
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> dict[int, Post]: ...


class BlockLookup(Protocol):
    """Bidirectional block lookup returning excluded user IDs for a viewer."""

    def for_viewer(self, viewer_id: int) -> frozenset[int]: ...


__all__ = ["BlockLookup", "SearchPostCards"]
