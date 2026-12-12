"""Batch-load restaurant details for discovery results."""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class RestaurantDetail:
    id: int
    name: str
    address: str | None
    latitude: float | None
    longitude: float | None


class SearchDetailsRepository:
    """Read restaurant fields in one query; post cards belong to PostSummaryBuilder."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_restaurants(self, restaurant_ids: list[int]) -> dict[int, RestaurantDetail]:
        if not restaurant_ids:
            return {}
        rows = self._session.execute(
            text("""
                SELECT id, name, address, latitude, longitude FROM rm_restaurants
                WHERE id = ANY(CAST(:ids AS bigint[]))
            """),
            {"ids": restaurant_ids},
        ).mappings()
        result: dict[int, RestaurantDetail] = {}
        for row in rows:
            item = RestaurantDetail(
                int(row["id"]),
                str(row["name"]),
                str(row["address"]) if row["address"] is not None else None,
                float(row["latitude"]) if row["latitude"] is not None else None,
                float(row["longitude"]) if row["longitude"] is not None else None,
            )
            result[item.id] = item
        return result
