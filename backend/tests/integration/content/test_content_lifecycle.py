from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tomateto._stubs.clock import Clock as StubClock
from tomateto.bootstrap.graphql_runtime import GraphQLScope
from tomateto.dataaccess.schema import (
    media_assets,
    media_cleanup_jobs,
    posts,
    trending_post_snapshots,
    trending_runs,
)
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext
from tomateto.presentation.graphql.schema import schema as root_schema
from tomateto.shared.pagination import CursorCodec, TrendingCursor

from .test_content_api import FrozenClock, Verifier, create, png
from .test_content_api import client as api_client  # noqa: F401


@pytest.fixture
def client(api_client: TestClient) -> TestClient:  # noqa: F811
    return api_client


def test_update_null_preserves_scalar_empty_string_clears_caption(
    client: TestClient, session: Session
) -> None:
    created = create(
        client, caption="original", priceRange="UNDER_50K", latitude=21.0, longitude=105.0
    )
    post = created["data"]["createPost"]  # type: ignore[index]
    post_id = post["id"]
    operation = """mutation($id:ID!,$input:UpdatePostInput!){updatePost(id:$id,input:$input){
      id caption priceRange latitude longitude updatedAt}}"""
    updated = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={
            "query": operation,
            "variables": {
                "id": post_id,
                "input": {"caption": None, "priceRange": None, "latitude": None, "longitude": None},
            },
        },
    ).json()
    assert "errors" not in updated
    assert updated["data"]["updatePost"]["caption"] == "original"
    assert updated["data"]["updatePost"]["priceRange"] == "UNDER_50K"
    assert updated["data"]["updatePost"]["latitude"] == 21.0
    cleared = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={"query": operation, "variables": {"id": post_id, "input": {"caption": ""}}},
    ).json()
    assert cleared["data"]["updatePost"]["caption"] is None
    denied = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-b"},
        json={"query": operation, "variables": {"id": post_id, "input": {"caption": "hijack"}}},
    ).json()
    assert denied["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_final_images_enqueue_and_delete_is_idempotent(
    client: TestClient, session: Session
) -> None:
    uploaded = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "POST"},
        files={"file": ("a.png", png())},
    ).json()
    created = create(client, images=[{"uploadId": uploaded["uploadId"], "position": 0}])
    post_id = created["data"]["createPost"]["id"]  # type: ignore[index]
    update_operation = "mutation($id:ID!){updatePost(id:$id,input:{images:[]}){id images{id}}}"
    updated = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={"query": update_operation, "variables": {"id": post_id}},
    ).json()
    assert updated["data"]["updatePost"]["images"] == []
    assert (
        session.scalar(
            select(media_assets.c.state).where(media_assets.c.id == UUID(uploaded["uploadId"]))
        )
        == "DELETE_PENDING"
    )
    assert session.scalar(select(func.count()).select_from(media_cleanup_jobs)) == 1
    assert client.get(uploaded["url"]).status_code == 404
    delete = "mutation($id:ID!){deletePost(id:$id){success}}"
    denied = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-b"},
        json={"query": delete, "variables": {"id": post_id}},
    ).json()
    assert denied["errors"][0]["extensions"]["code"] == "FORBIDDEN"
    for _ in range(2):
        response = client.post(
            "/graphql",
            headers={"Authorization": "Bearer test-a"},
            json={"query": delete, "variables": {"id": post_id}},
        ).json()
        assert response["data"]["deletePost"]["success"]


def test_my_posts_includes_owner_hidden_but_public_does_not(
    client: TestClient, session: Session
) -> None:
    create(client)
    session.execute(update(posts).values(is_hidden=True))
    mine = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={"query": "{myPosts{edges{node{id}}}}"},
    ).json()
    assert len(mine["data"]["myPosts"]["edges"]) == 1
    guest = client.post(
        "/graphql", json={"query": '{profilePosts(userId:"1"){edges{node{postId}}}}'}
    ).json()
    assert guest["data"]["profilePosts"]["edges"] == []


def test_trending_pages_pin_run_when_new_run_is_published(
    client: TestClient, session: Session
) -> None:
    query = """query($page:PageInput){feed(mode:TRENDING,page:$page){edges{node{id}}
      pageInfo{endCursor hasNextPage}}}"""
    assert client.post("/graphql", json={"query": query}).json()["data"]["feed"]["edges"] == []
    ids = []
    for i in range(3):
        result = create(client, f"Món {i}")
        ids.append(int(result["data"]["createPost"]["id"]))  # type: ignore[index]
    now = FrozenClock().now()

    def publish() -> int:
        run_id = session.execute(
            trending_runs.insert()
            .values(
                published_at=now,
                window_start=now - timedelta(days=7),
                window_end=now,
                formula_version="content-test-fixture",
            )
            .returning(trending_runs.c.id)
        ).scalar_one()
        session.execute(
            trending_post_snapshots.insert(),
            [
                {"run_id": run_id, "post_id": pid, "score": Decimal(10 - index)}
                for index, pid in enumerate(ids)
            ],
        )
        return int(run_id)

    run = publish()
    first = client.post(
        "/graphql", json={"query": query, "variables": {"page": {"first": 1}}}
    ).json()
    cursor = first["data"]["feed"]["pageInfo"]["endCursor"]
    publish()
    next_page = client.post(
        "/graphql", json={"query": query, "variables": {"page": {"first": 1, "after": cursor}}}
    ).json()
    assert next_page["data"]["feed"]["edges"][0]["node"]["id"] == str(ids[1])
    decoded = CursorCodec().decode(
        next_page["data"]["feed"]["pageInfo"]["endCursor"], "TRENDING", scope="trending-posts:None"
    )
    assert isinstance(decoded, TrendingCursor)
    assert decoded.run_id == run


def test_invalid_new_image_rolls_back_update_and_keeps_old_asset(
    client: TestClient, session: Session
) -> None:
    uploaded = client.post(
        "/media/uploads",
        headers={"Authorization": "Bearer test-a"},
        data={"purpose": "POST"},
        files={"file": ("a.png", png())},
    ).json()
    result = create(
        client, caption="before", images=[{"uploadId": uploaded["uploadId"], "position": 0}]
    )
    post_id = result["data"]["createPost"]["id"]  # type: ignore[index]
    changed = client.post(
        "/graphql",
        headers={"Authorization": "Bearer test-a"},
        json={
            "query": """mutation($id:ID!){updatePost(id:$id,input:{caption:"after",images:[
          {uploadId:"00000000-0000-0000-0000-000000000001",position:0}]}){id}}""",
            "variables": {"id": post_id},
        },
    ).json()
    assert changed["errors"][0]["extensions"]["code"] == "VALIDATION_FAILED"
    assert session.scalar(select(posts.c.caption).where(posts.c.id == int(post_id))) == "before"
    assert (
        session.scalar(
            select(media_assets.c.state).where(media_assets.c.id == UUID(uploaded["uploadId"]))
        )
        == "ATTACHED"
    )
    assert session.scalar(select(func.count()).select_from(media_cleanup_jobs)) == 0


def test_root_schema_exposes_and_executes_s10_operations(session: Session) -> None:
    context = RequestContext(
        principal=Principal(1, uuid4(), 0),
        scope=GraphQLScope(session, Verifier()),
        clock=StubClock(),
    )
    created = root_schema.execute_sync(
        'mutation{createPost(input:{dishName:"Bún chả"}){id}}',
        context_value=context,
    )
    assert created.errors is None
    assert created.data is not None
    post_id = created.data["createPost"]["id"]

    updated = root_schema.execute_sync(
        'mutation($id:ID!){updatePost(id:$id,input:{caption:"Ngon"}){id caption}}',
        variable_values={"id": post_id},
        context_value=context,
    )
    assert updated.errors is None
    assert updated.data == {"updatePost": {"id": post_id, "caption": "Ngon"}}

    mine = root_schema.execute_sync(
        "{myPosts{edges{node{id caption}}}}",
        context_value=context,
    )
    assert mine.errors is None
    assert mine.data == {"myPosts": {"edges": [{"node": {"id": post_id, "caption": "Ngon"}}]}}

    trending = root_schema.execute_sync(
        "{feed(mode:TRENDING){edges{node{id}}}}",
        context_value=context,
    )
    assert trending.errors is None
    assert trending.data == {"feed": {"edges": []}}

    deleted = root_schema.execute_sync(
        "mutation($id:ID!){deletePost(id:$id){success}}",
        variable_values={"id": post_id},
        context_value=context,
    )
    assert deleted.errors is None
    assert deleted.data == {"deletePost": {"success": True}}
