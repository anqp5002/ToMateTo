"""Select public venues within five kilometres of the request location."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import floor

from tomateto.service_kit.pagination import MAX_PAGE_SIZE
from tomateto.services.discovery.business.geo import distance_meters
from tomateto.services.discovery.dataaccess.search_repository import (
    NearbyCandidate,
    SearchRepository,
)

RADIUS_METERS = 5_000


@dataclass(frozen=True)
class NearbyMatch:
    restaurant: NearbyCandidate
    distance_meters: int


@dataclass(frozen=True)
class NearbyResult:
    used_default_location: bool
    places: list[NearbyMatch]


def select_nearby_places(
    candidates: Iterable[NearbyCandidate], latitude: float, longitude: float
) -> list[NearbyMatch]:
    ranked: list[tuple[float, NearbyCandidate]] = []
    for candidate in candidates:
        distance = distance_meters(latitude, longitude, candidate.latitude, candidate.longitude)
        if distance <= RADIUS_METERS:
            ranked.append((distance, candidate))

    ranked.sort(key=lambda entry: (entry[0], entry[1].restaurant_id))
    return [
        NearbyMatch(candidate, floor(distance + 0.5))
        for distance, candidate in ranked[:MAX_PAGE_SIZE]
    ]


class NearbyService:
    def __init__(
        self, repository: SearchRepository, *, default_location: tuple[float, float]
    ) -> None:
        self._repository = repository
        self._default_location = default_location

    def find_nearby(self, location: tuple[float, float] | None) -> NearbyResult:
        latitude, longitude = self._default_location if location is None else location
        # Q07 reads public restaurant records. User blocks apply to user-authored posts.
        candidates = self._repository.find_nearby(latitude, longitude, RADIUS_METERS)
        return NearbyResult(
            used_default_location=location is None,
            places=select_nearby_places(candidates, latitude, longitude),
        )
