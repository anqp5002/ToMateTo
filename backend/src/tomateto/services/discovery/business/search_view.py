"""Batch projection of search hits; post cards are supplied by Lead's adapter."""

from dataclasses import dataclass

from tomateto.service_kit.common_types import Post
from tomateto.service_kit.errors import IntegrationError, SystemError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.business.search_service import DiscoverySearchService
from tomateto.services.discovery.contracts import SearchPostCards as SearchPostCards
from tomateto.services.discovery.dataaccess.page import Edge, RepositoryPage
from tomateto.services.discovery.dataaccess.search_details import (
    RestaurantDetail,
    SearchDetailsRepository,
)
from tomateto.services.discovery.dataaccess.search_repository import SearchHit, SearchKind

MAX_REFILL_ROUNDS = 100


@dataclass(frozen=True)
class SearchView:
    page: RepositoryPage[SearchHit]
    restaurants: dict[int, RestaurantDetail]
    posts: dict[int, Post]


class SearchViewService:
    def __init__(
        self,
        search: DiscoverySearchService,
        details: SearchDetailsRepository,
        post_cards: SearchPostCards | None,
    ) -> None:
        self._search = search
        self._details = details
        self._post_cards = post_cards

    def search(
        self,
        query: str,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
        type_filter: SearchKind | None = None,
    ) -> SearchView:
        edges: list[Edge[SearchHit]] = []
        restaurants: dict[int, RestaurantDetail] = {}
        posts: dict[int, Post] = {}
        after = page.after
        for _ in range(MAX_REFILL_ROUNDS):
            batch = self._search.search(
                query,
                PageRequest(first=page.first, after=after),
                viewer_id,
                excluded_user_ids=excluded_user_ids,
                type_filter=type_filter,
            )
            restaurant_ids = [hit.item_id for hit in batch.items if hit.kind == "RESTAURANT"]
            post_ids = [hit.item_id for hit in batch.items if hit.kind == "POST"]
            batch_restaurants = self._details.list_restaurants(restaurant_ids)
            batch_posts: dict[int, Post] = {}
            if post_ids:
                if self._post_cards is None:
                    raise IntegrationError("Chức năng tìm bài viết tạm thời chưa sẵn sàng.")
                batch_posts = self._post_cards.build_search_cards(
                    post_ids, viewer_id, excluded_user_ids=excluded_user_ids
                )
            edges.extend(
                edge
                for edge in batch.edges
                if edge.node.kind == "DISH"
                or (edge.node.kind == "RESTAURANT" and edge.node.item_id in batch_restaurants)
                or (edge.node.kind == "POST" and edge.node.item_id in batch_posts)
            )
            restaurants.update(batch_restaurants)
            posts.update(batch_posts)
            if len(edges) > page.first or not batch.has_next:
                break
            if batch.next_cursor is None or batch.next_cursor == after:
                raise SystemError("Không thể tải trang kết quả.")
            after = batch.next_cursor
        else:
            raise SystemError("Không thể tải trang kết quả.")
        return SearchView(
            RepositoryPage(edges[: page.first], len(edges) > page.first), restaurants, posts
        )
