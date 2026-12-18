"""UC-17 algorithm checks without PostgreSQL or a network request."""

from decimal import Decimal

from tomateto.services.discovery.business.random_dish import (
    RandomDishConfig,
    RandomDishSuggestion,
    choose_dish,
)
from tomateto.services.discovery.dataaccess.trending_repository import CatalogDish, TrendingDish


def test_tc_be_1701_fixed_index_selects_third_catalog_dish() -> None:
    catalog = [CatalogDish(2, "Bún"), CatalogDish(3, "Phở")]

    result = choose_dish(
        [TrendingDish(1, "Cơm", Decimal(5))], catalog, RandomDishConfig(), lambda _: 2
    )

    assert result == RandomDishSuggestion("READY", catalog[1], "Món gợi ý từ danh mục")


def test_pool_refills_from_trending_when_catalog_is_short() -> None:
    config = RandomDishConfig(pool_size=4, trend_percent=50)
    trending = [TrendingDish(item, f"Món {item}", Decimal(5 - item)) for item in range(1, 5)]
    seeds = [CatalogDish(5, "Phở")]

    indices = iter(range(4))
    results = [choose_dish(trending, seeds, config, lambda _: next(indices)) for _ in range(4)]

    assert results == [
        RandomDishSuggestion("READY", CatalogDish(1, "Món 1"), "Món đang được quan tâm"),
        RandomDishSuggestion("READY", CatalogDish(2, "Món 2"), "Món đang được quan tâm"),
        RandomDishSuggestion("READY", CatalogDish(3, "Món 3"), "Món đang được quan tâm"),
        RandomDishSuggestion("READY", seeds[0], "Món gợi ý từ danh mục"),
    ]
