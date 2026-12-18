"""Nearby boundary and output rounding from DOC 7.3-A.1."""

import pytest

from tomateto.services.discovery.business import nearby_service
from tomateto.services.discovery.dataaccess.search_repository import NearbyCandidate


def test_tc_be_1603_radius_is_checked_before_display_rounding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    distances = {1.0: 4_999.5, 2.0: 5_000.0, 3.0: 5_000.1, 4.0: 5_001.0}
    monkeypatch.setattr(
        nearby_service, "distance_meters", lambda _lat, _lon, lat, _rest_lon: distances[lat]
    )
    candidates = [
        NearbyCandidate(1, "Ngoài bán kính", 3.0, 0.0),
        NearbyCandidate(2, "Đúng giới hạn", 2.0, 0.0),
        NearbyCandidate(3, "Gần nhất", 1.0, 0.0),
        NearbyCandidate(4, "Đồng hạng sau", 2.0, 0.0),
        NearbyCandidate(5, "Ngoài một mét", 4.0, 0.0),
    ]

    places = nearby_service.select_nearby_places(candidates, 0.0, 0.0)

    assert [place.restaurant.restaurant_id for place in places] == [3, 2, 4]
    assert [place.distance_meters for place in places] == [5_000, 5_000, 5_000]
