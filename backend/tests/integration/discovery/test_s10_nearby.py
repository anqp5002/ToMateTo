"""Nearby Places through the real GraphQL entry point and PostgreSQL."""

from collections.abc import Iterator
from math import ceil, degrees
from time import perf_counter

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import sessionmaker
from starlette.testclient import TestClient

from tomateto.business.identity.config import IdentityConfig
from tomateto.main import app

QUERY = """
    query Nearby($location: LocationInput) {
        nearbyPlaces(location: $location) {
            usedDefaultLocation
            places { id name latitude longitude distanceMeters }
        }
    }
"""


@pytest.fixture
def nearby_client(
    db_connection: Connection, identity_config: IdentityConfig, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("JWT_SECRET", identity_config.jwt_secret)
    monkeypatch.setenv("OTP_PEPPER", identity_config.otp_pepper)
    monkeypatch.setenv("ASSISTANT_DEFAULT_LATITUDE", "21.0285")
    monkeypatch.setenv("ASSISTANT_DEFAULT_LONGITUDE", "105.8542")
    session_factory = sessionmaker(
        bind=db_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    with TestClient(app) as client:
        app.state.graphql_session_factory = session_factory
        yield client


def _restaurant(
    db_connection: Connection, name: str, latitude: float | None, longitude: float | None
) -> str:
    return str(
        db_connection.execute(
            text(
                "INSERT INTO restaurants (name, name_normalized, latitude, longitude)"
                " VALUES (:name, :normalized, :latitude, :longitude) RETURNING id"
            ),
            {
                "name": name,
                "normalized": name.lower(),
                "latitude": latitude,
                "longitude": longitude,
            },
        ).scalar_one()
    )


def _restaurant_batch(db_connection: Connection, latitude: float, longitude: float) -> list[str]:
    # Create the nearer venues last so an early SQL LIMIT would omit them.
    distant_first = [
        _restaurant(
            db_connection,
            f"Quán {meters}",
            latitude + degrees(meters / 6_371_000),
            longitude,
        )
        for meters in range(4_800, 0, -80)
    ]
    return list(reversed(distant_first))


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        pytest.param(0.0, 0.0, id="S10-TC-BE-1601-zero"),
        pytest.param(21.0, 105.0, id="S10-TC-BE-1601-hanoi"),
    ],
)
def test_explicit_location_filters_before_limiting(
    nearby_client: TestClient, db_connection: Connection, lat: float, lon: float
) -> None:
    expected = _restaurant_batch(db_connection, lat, lon)
    _restaurant(db_connection, "Quán 6 km", lat + degrees(6_000 / 6_371_000), lon)
    _restaurant(db_connection, "Trong bounding box nhưng ngoài vòng tròn", lat + 0.04, lon + 0.04)
    _restaurant(db_connection, "Không có vị trí", None, None)
    response = nearby_client.post(
        "/graphql",
        json={"query": QUERY, "variables": {"location": {"latitude": lat, "longitude": lon}}},
    )

    assert response.status_code == 200
    assert "errors" not in response.json()
    nearby = response.json()["data"]["nearbyPlaces"]
    assert nearby["usedDefaultLocation"] is False
    assert [place["id"] for place in nearby["places"]] == expected[:50]
    assert [place["distanceMeters"] for place in nearby["places"]] == list(range(80, 4_001, 80))


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        pytest.param(91, 105, id="S10-TC-BE-1602-latitude"),
        pytest.param(0, -181, id="S10-TC-BE-1602-longitude"),
    ],
)
def test_invalid_location_has_field_error(nearby_client: TestClient, lat: int, lon: int) -> None:
    response = nearby_client.post(
        "/graphql",
        json={"query": QUERY, "variables": {"location": {"latitude": lat, "longitude": lon}}},
    )

    assert response.status_code == 200
    error = response.json()["errors"][0]
    assert error["extensions"]["code"] == "VALIDATION_FAILED"
    assert any(
        field_error["field"] == "location" and field_error["code"] == "LOCATION_INVALID"
        for field_error in error["extensions"]["fieldErrors"]
    )


@pytest.mark.parametrize(
    "attempts",
    [
        pytest.param(1, id="S10-TC-BE-1603-default-location"),
        pytest.param(20, id="TC-BE-N0301-p95"),
    ],
)
def test_default_location_returns_the_nearest_fifty_within_two_seconds(
    nearby_client: TestClient, db_connection: Connection, attempts: int
) -> None:
    expected = _restaurant_batch(db_connection, 21.0285, 105.8542)
    _restaurant(db_connection, "Quán ngoài 5 km", 21.0285 + degrees(6_000 / 6_371_000), 105.8542)
    durations = []
    for _ in range(attempts):
        start = perf_counter()
        response = nearby_client.post("/graphql", json={"query": QUERY})
        durations.append(perf_counter() - start)

        assert response.status_code == 200
        assert "errors" not in response.json()
        nearby = response.json()["data"]["nearbyPlaces"]
        assert nearby["usedDefaultLocation"] is True
        assert [place["id"] for place in nearby["places"]] == expected[:50]
        assert [place["distanceMeters"] for place in nearby["places"]] == list(range(80, 4_001, 80))

    p95 = sorted(durations)[ceil(0.95 * attempts) - 1]
    print(f"nearbyPlaces ({attempts} requests): p95={p95:.4f}s")
    assert p95 <= 2


def test_no_nearby_restaurants_returns_empty_places(
    nearby_client: TestClient, db_connection: Connection
) -> None:
    _restaurant(db_connection, "Quán Hà Nội", 21.0285, 105.8542)
    response = nearby_client.post(
        "/graphql",
        json={"query": QUERY, "variables": {"location": {"latitude": 0, "longitude": 0}}},
    )

    assert response.status_code == 200
    assert "errors" not in response.json()
    assert response.json()["data"]["nearbyPlaces"] == {
        "usedDefaultLocation": False,
        "places": [],
    }
