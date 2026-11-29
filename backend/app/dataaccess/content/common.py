"""Domain snapshots and normalization; no provider I/O or implicit commit."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, cast

from app.domain.content.records import (
    DishRecord,
    MediaAssetRecord,
    MediaCleanupJobRecord,
    PostImageRecord,
    PostRecord,
    RestaurantRecord,
)

Record = (
    DishRecord
    | MediaAssetRecord
    | MediaCleanupJobRecord
    | PostImageRecord
    | PostRecord
    | RestaurantRecord
)


def snapshot[T: Record](cls: type[T], row: Any) -> T:
    return cast(T, cls(**dict(row)))


def values(record: Record, *, include_id: bool = True) -> dict[str, Any]:
    result = asdict(record)
    if not include_id or result.get("id") == 0:
        result.pop("id", None)
    return result
