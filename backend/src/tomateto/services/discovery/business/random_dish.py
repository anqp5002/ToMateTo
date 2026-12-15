"""UC-17: combine two ranked sources and choose uniformly from the final pool."""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from secrets import randbelow
from typing import Literal, Protocol

from sqlalchemy.orm import Session

from tomateto.service_kit.pagination import MAX_PAGE_SIZE
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.services.discovery.dataaccess.trending_repository import (
    CatalogDish,
    TrendingDish,
    TrendingSnapshotRepository,
)


@dataclass(frozen=True, slots=True)
class RandomDishConfig:
    # The proposed 40-item, 70/30 pool remains subject to Lead/DB review of Q08.
    pool_size: int = 40
    trend_percent: int = 70

    def __post_init__(self) -> None:
        if not 1 <= self.pool_size <= MAX_PAGE_SIZE:
            raise ValueError(f"RANDOM_DISH_POOL_SIZE must be between 1 and {MAX_PAGE_SIZE}.")
        if not 0 <= self.trend_percent <= 100:
            raise ValueError("RANDOM_DISH_TREND_PERCENT must be between 0 and 100.")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "RandomDishConfig":
        source = os.environ if env is None else env
        return cls(
            pool_size=int(source.get("RANDOM_DISH_POOL_SIZE", "40")),
            trend_percent=int(source.get("RANDOM_DISH_TREND_PERCENT", "70")),
        )


@dataclass(frozen=True, slots=True)
class RandomDishSuggestion:
    state: Literal["READY", "EMPTY"]
    dish: CatalogDish | None = None
    reason: str | None = None


def choose_dish(
    trending: list[TrendingDish],
    seed: list[CatalogDish],
    config: RandomDishConfig,
    choose_index: Callable[[int], int],
) -> RandomDishSuggestion:
    """Choose one item from two ordered, disjoint candidate sources."""
    size = config.pool_size
    trend_quota = size * config.trend_percent // 100
    seed_quota = size - trend_quota
    # Each source can fill the other source's unfilled quota.
    trend_count = min(len(trending), size - min(len(seed), seed_quota))
    seed_count = min(len(seed), size - min(len(trending), trend_quota))
    pool = [
        RandomDishSuggestion(
            "READY", CatalogDish(dish.dish_id, dish.name), "Món đang được quan tâm"
        )
        for dish in trending[:trend_count]
    ]
    pool.extend(
        RandomDishSuggestion("READY", dish, "Món gợi ý từ danh mục") for dish in seed[:seed_count]
    )
    if not pool:
        return RandomDishSuggestion("EMPTY")
    return pool[choose_index(len(pool))]


class SeedCatalog(Protocol):
    """Public seed dishes, excluding eligible items from the entire trending run."""

    def list_seed_dishes(
        self, limit: int, *, run_id: int | None, excluded_user_ids: frozenset[int]
    ) -> list[CatalogDish]: ...


class RandomDishService:
    def __init__(
        self,
        session: Session,
        *,
        config: RandomDishConfig,
        catalog: SeedCatalog,
        choose_index: Callable[[int], int] = randbelow,
    ) -> None:
        self._repository = TrendingSnapshotRepository(session)
        self._catalog = catalog
        self._config = config
        self._choose_index = choose_index

    def choose_random_dish(
        self,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
    ) -> RandomDishSuggestion:
        run = self._repository.latest_run()
        run_id = run.id if run else None
        size = self._config.pool_size
        trending = (
            self._repository.list_dishes(
                run_id, PageRequest(first=size), viewer_id, excluded_user_ids=excluded_user_ids
            ).items
            if run_id is not None
            else []
        )
        seed = self._catalog.list_seed_dishes(
            size, run_id=run_id, excluded_user_ids=excluded_user_ids
        )

        return choose_dish(trending, seed, self._config, self._choose_index)
