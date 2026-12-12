"""Regression coverage for partial edits and recoverable image validation errors."""

from datetime import timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import media_assets, post_images, posts, restaurants
from tomateto.services.content.dataaccess.restaurant_repo import RestaurantRepository

from .test_content_api import FrozenClock, create, png
from .test_content_api import client as api_client  # noqa: F401


@pytest.fixture
def client(api_client: TestClient) -> TestClient:  # noqa: F811
    return api_client


def patch(client: TestClient, post_id: str, fields: dict[str, object]) -> dict[str, object]:
    response = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={
            "query": """mutation($id:ID!,$input:UpdatePostInput!){
              updatePost(id:$id,input:$input){id caption latitude longitude
                restaurant{id name}}}""",
            "variables": {"id": post_id, "input": fields},
        },
    )
    return response.json()  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("fields", "latitude", "longitude"),
    [
        ({"latitude": 21.1}, 21.1, 105.0),
        ({"longitude": 106.0}, 21.0, 106.0),
        ({"latitude": None, "longitude": 106.0}, 21.0, 106.0),
        ({"latitude": None, "longitude": None}, 21.0, 105.0),
    ],
)
def test_partial_coordinates_merge_before_pair_validation(
    client: TestClient, fields: dict[str, object], latitude: float, longitude: float
) -> None:
    created = create(client, latitude=21.0, longitude=105.0)
    post_id = created["data"]["createPost"]["id"]  # type: ignore[index]
    result = patch(client, post_id, fields)
    assert "errors" not in result
    value = result["data"]["updatePost"]  # type: ignore[index]
    assert (value["latitude"], value["longitude"]) == (latitude, longitude)


def test_missing_coordinate_counterpart_still_rolls_back(
    client: TestClient, session: Session
) -> None:
    created = create(client, caption="before")
    post_id = created["data"]["createPost"]["id"]  # type: ignore[index]
    result = patch(client, post_id, {"latitude": 21.0, "caption": "after"})
    assert result["errors"][0]["extensions"]["fieldErrors"][0]["code"] == "LOCATION_INVALID"  # type: ignore[index]
    row = session.execute(select(posts).where(posts.c.id == int(post_id))).mappings().one()
    assert (row["latitude"], row["longitude"], row["caption"]) == (None, None, "before")
    assert "errors" in create(client, latitude=21.0)
    assert "errors" in patch(client, post_id, {"latitude": 91.0, "longitude": 105.0})


def test_new_restaurant_uses_the_complete_merged_coordinate_pair(
    client: TestClient, session: Session
) -> None:
    created = create(client, latitude=21.0, longitude=105.0)
    post_id = created["data"]["createPost"]["id"]  # type: ignore[index]
    result = patch(client, post_id, {"restaurantName": "New place", "latitude": 21.1})
    assert "errors" not in result
    restaurant_id = int(result["data"]["updatePost"]["restaurant"]["id"])  # type: ignore[index]
    record = RestaurantRepository(session).find_by_id(restaurant_id)
    assert record is not None
    assert (record.latitude, record.longitude) == (21.1, 105.0)


def test_echoed_restaurant_name_preserves_only_the_current_reference(
    client: TestClient, session: Session
) -> None:
    repo = RestaurantRepository(session)
    current = repo.create("Existing restaurant")
    # Same names remain allowed in the catalog; this fix must not guess deduplication.
    repo.create(current.name)
    created = create(client, restaurantId=str(current.id))
    post_id = created["data"]["createPost"]["id"]  # type: ignore[index]
    before = session.scalar(select(func.count()).select_from(restaurants))
    result = patch(client, post_id, {"restaurantName": current.name, "caption": "edited"})
    assert "errors" not in result
    assert result["data"]["updatePost"]["restaurant"]["id"] == str(current.id)  # type: ignore[index]
    assert session.scalar(select(func.count()).select_from(restaurants)) == before
    # A new name explicitly requested by the user still creates a separate restaurant.
    other = repo.create("Other restaurant")
    result = patch(client, post_id, {"restaurantName": other.name})
    assert "errors" not in result
    new_id = result["data"]["updatePost"]["restaurant"]["id"]  # type: ignore[index]
    assert new_id not in {str(current.id), str(other.id)}


@pytest.mark.parametrize(
    ("reason", "code"), [("expired", "IMAGE_EXPIRED"), ("purpose", "IMAGE_PURPOSE")]
)
def test_update_identifies_rejected_new_image_and_rolls_back_all_consumption(
    client: TestClient, session: Session, reason: str, code: str
) -> None:
    uploads = [
        client.post(
            "/media/uploads",
            headers={"Authorization": "Bearer test-a"},
            data={"purpose": "POST"},
            files={"file": ("photo.png", png())},
        ).json()["uploadId"]
        for _ in range(3)
    ]
    created = create(client, images=[{"uploadId": uploads[0], "position": 0}])
    original = created["data"]["createPost"]  # type: ignore[index]
    bad_id = UUID(uploads[2])
    changes: dict[str, object] = (
        {
            "created_at": FrozenClock().now() - timedelta(days=2),
            "expires_at": FrozenClock().now() - timedelta(hours=1),
        }
        if reason == "expired"
        else {"purpose": "AVATAR"}
    )
    session.execute(update(media_assets).where(media_assets.c.id == bad_id).values(**changes))
    result = patch(
        client,
        original["id"],
        {
            "images": [
                {"imageId": original["images"][0]["id"], "position": 0},
                {"uploadId": uploads[1], "position": 1},
                {"uploadId": uploads[2], "position": 2},
            ]
        },
    )
    error = result["errors"][0]["extensions"]  # type: ignore[index]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["fieldErrors"][0]["field"] == "images.2"
    assert error["fieldErrors"][0]["code"] == code
    states = {
        row.id: row.state
        for row in session.execute(select(media_assets.c.id, media_assets.c.state))
    }
    assert [states[UUID(asset)] for asset in uploads] == ["ATTACHED", "PENDING", "PENDING"]
    assert (
        session.scalar(
            select(func.count())
            .select_from(post_images)
            .where(post_images.c.post_id == int(original["id"]))
        )
        == 1
    )
