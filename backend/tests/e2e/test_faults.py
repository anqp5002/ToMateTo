"""Sprint C, run with pytest -m cluster tests/e2e/test_faults.py after building the QA image."""

import json
import os
import secrets
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import bcrypt
import httpx
import psycopg
import pytest
import redis
from PIL import Image

from tests.e2e.cluster import Cluster, disposable_cluster, eventually
from tomateto.service_kit.events import Event
from tomateto.service_kit.pagination import CursorCodec, TrendingCursor
from tomateto.service_kit.stream import RedisStreamTransport, stream_name_for

pytestmark = pytest.mark.cluster

VIEWER = "{viewer{id}}"
DISCOVERY = "{randomDish{state}}"
UNREAD = "{unreadNotificationCount}"
LIKE = "mutation($id:ID!){setLike(postId:$id,liked:true){postId liked likeCount}}"


class Scenario:
    def __init__(
        self, cluster: Cluster, db: psycopg.Connection[Any], client: redis.Redis, edge: httpx.Client
    ) -> None:
        self.cluster = cluster
        self.db = db
        self.redis = client
        self.edge = edge
        self.author, self.owner = self.login("Minh")
        self.viewer, self.reader = self.login("Lan")

    def request(self, query: str, token: str = "", **variables: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        rid = str(uuid4())
        response = self.edge.post(
            "/graphql",
            headers={**headers, "x-request-id": rid},
            json={"query": query, "variables": variables},
        )
        assert response.status_code == 200, response.text
        assert response.headers["x-request-id"] == rid
        self.last_request_id = rid
        return dict(response.json())

    def gql(self, query: str, token: str = "", **variables: Any) -> dict[str, Any]:
        body = self.request(query, token, **variables)
        assert not body.get("errors"), body["errors"]
        return dict(body["data"])

    def login(self, name: str) -> tuple[str, str]:
        email = uuid4().hex + "@example.test"
        password = secrets.token_urlsafe(16)
        self.db.execute(
            "INSERT INTO identity.users(email,email_normalized,display_name,password_hash,"
            "bio,public_profile_fields) VALUES(%s,%s,%s,%s,'private','{displayName}')",
            (email, email, name, bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()),
        )
        data = self.gql(
            "mutation($i:LoginInput!){login(input:$i){accessToken user{id}}}",
            i={"email": email, "password": password},
        )["login"]
        return str(data["user"]["id"]), str(data["accessToken"])

    def post(self) -> str:
        image = BytesIO()
        Image.new("RGB", (64, 48), "green").save(image, format="PNG")
        upload = self.edge.post(
            "/media/uploads",
            headers={"Authorization": f"Bearer {self.owner}"},
            files={"file": ("dish.png", image.getvalue(), "image/png")},
            data={"purpose": "POST"},
        )
        assert upload.status_code == 201, upload.text
        data = self.gql(
            "mutation($i:CreatePostInput!){createPost(input:$i){id}}",
            self.owner,
            i={
                "dishName": "Phở Sprint C",
                "images": [{"position": 0, "uploadId": upload.json()["uploadId"]}],
            },
        )
        return str(data["createPost"]["id"])

    def like(self, post: str) -> str:
        result = self.gql(LIKE, self.reader, id=post)["setLike"]
        assert result == {"postId": post, "liked": True, "likeCount": 1}
        row = self.db.execute(
            "SELECT id FROM social.outbox WHERE type='PostLiked' " "AND data->>'postId'=%s", (post,)
        ).fetchone()
        assert row
        return str(row[0])

    def notifications(self, post: str) -> int:
        row = self.db.execute(
            "SELECT count(*) FROM notification.notifications "
            "WHERE post_id=%s AND user_id=%s AND actor_id=%s AND type='LIKE'",
            (post, self.author, self.viewer),
        ).fetchone()
        assert row
        return int(row[0])

    def messages(self, stream: str) -> list[tuple[str, dict[str, str]]]:
        return cast(list[tuple[str, dict[str, str]]], self.redis.xrange(stream))

    def processed(self, event: Event) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM social.processed_events s JOIN discovery.processed_events d "
                "ON d.event_id=s.event_id WHERE s.consumer='social' AND d.consumer='discovery' "
                "AND s.event_id=%s",
                (event.id,),
            ).fetchone()
            is not None
        )


@pytest.fixture(scope="module")
def live() -> Iterator[Scenario]:
    with (
        disposable_cluster() as cluster,
        psycopg.connect(
            host="127.0.0.1",
            port=cluster.port("postgres", 5432),
            user="tomateto",
            password=cluster.db_password,
            dbname="tomateto",
            autocommit=True,
        ) as db,
        redis.Redis(
            host="127.0.0.1",
            port=cluster.port("redis", 6379),
            decode_responses=True,
            socket_timeout=4,
        ) as client,
        httpx.Client(
            base_url=f"http://127.0.0.1:{cluster.port('edge-proxy',8000)}",
            timeout=12,
            trust_env=False,
        ) as edge,
    ):
        yield Scenario(cluster, db, client, edge)


@pytest.mark.parametrize(
    ("service", "query"),
    [
        ("identity", VIEWER),
        ("content", "{feed(mode:LATEST){edges{node{id}}}}"),
        ("social", "{myCollections{edges{node{id}}}}"),
        ("notification", UNREAD),
        ("discovery", DISCOVERY),
    ],
)
def test_service_offline(live: Scenario, service: str, query: str) -> None:
    live.gql(query, live.reader)
    with live.cluster.stopped(service):
        body = live.request(query, live.reader)
        assert body.get("errors"), body
        assert all(
            e["extensions"]["code"] == "INTEGRATION_UNAVAILABLE" for e in body["errors"]
        ), body
        if service == "social":
            live.redis.delete(f"blocks:{live.author}")
            saved = live.gql(
                'mutation{createPost(input:{dishName:"Bún QA",caption:"QA86"}){id}}',
                live.owner,
            )["createPost"]
            assert live.db.execute(
                "SELECT count(*) FROM content.posts p JOIN content.outbox o "
                "ON o.data->>'postId'=p.id::text WHERE p.caption='QA86' "
                "AND o.type='PostCreated' AND p.id=%s",
                (saved["id"],),
            ).fetchone() == (1,)
        # Probe an independent, working subgraph during the outage.
        live.gql(DISCOVERY if service != "discovery" else VIEWER, live.reader)
    live.gql(query, live.reader)


def test_slow_redis(live: Scenario) -> None:
    # CLIENT PAUSE expires server-side, even if the test process is interrupted.
    live.redis.client_pause(650)
    start = time.monotonic()
    assert live.gql(VIEWER, live.reader)["viewer"]["id"] == live.viewer
    assert 0.5 <= time.monotonic() - start < 5
    assert live.redis.ping()


def test_relay_restart_and_redelivery(live: Scenario) -> None:
    post = live.post()
    with live.cluster.stopped("social-relay"):
        event_id = live.like(post)
        assert live.db.execute(
            "SELECT 1 FROM social.outbox WHERE id=%s AND published_at IS NULL", (event_id,)
        ).fetchone()
        assert live.notifications(post) == 0
    eventually(lambda: live.notifications(post) == 1)
    stream = stream_name_for("PostLiked")
    payload = next(
        row["event"]
        for _, row in live.messages(stream)
        if json.loads(row["event"])["id"] == event_id
    )
    duplicate = live.redis.xadd(stream, {"event": payload})

    def consumed() -> bool:
        return any(
            group["name"] == "notification"
            and group["last-delivered-id"] == duplicate
            and group["pending"] == 0
            for group in cast(list[dict[str, Any]], live.redis.xinfo_groups(stream))
        )

    eventually(consumed)
    assert live.notifications(post) == 1
    assert live.db.execute(
        "SELECT 1 FROM social.outbox WHERE id=%s AND published_at IS NOT NULL", (event_id,)
    ).fetchone()


def test_out_of_order_post_events(live: Scenario) -> None:
    bus = RedisStreamTransport(client=live.redis)
    now = datetime.now(UTC)
    post = "99999991"
    data = {
        "postId": post,
        "authorId": live.author,
        "dishId": "11",
        "dishName": "Bún",
        "createdAt": now.isoformat(),
        "tags": [],
        "restaurant": None,
        "firstImageUrl": None,
        "caption": None,
        "isHidden": False,
    }

    def deliver(kind: str, offset: int, payload: dict[str, Any]) -> None:
        event = Event(uuid4(), kind, 1, now + timedelta(seconds=offset), "content", payload)
        bus.publish(event)
        eventually(lambda: live.processed(event))

    deliver("PostUpdated", 2, {**data, "isHidden": True})
    deliver("PostCreated", 0, data)
    assert live.db.execute(
        "SELECT is_hidden FROM social.author_posts WHERE post_id=%s", (post,)
    ).fetchone() == (True,)
    deliver("PostDeleted", 3, {"postId": post})
    deliver("PostUpdated", 1, data)
    assert (
        live.db.execute(
            "SELECT 1 FROM discovery.search_documents WHERE post_id=%s", (post,)
        ).fetchone()
        is None
    )
    assert (
        live.db.execute("SELECT 1 FROM social.author_posts WHERE post_id=%s", (post,)).fetchone()
        is None
    )


def test_social_profile_permissions(live: Scenario) -> None:
    post = live.post()
    eventually(
        lambda: live.db.execute(
            "SELECT 1 FROM social.author_posts WHERE post_id=%s", (post,)
        ).fetchone()
        is not None
    )
    query = """query($id:ID!){
      profile(userId:$id){id displayName bio visibleFields}
      profilePosts(userId:$id){edges{node{postId authorId}}}
    }"""
    for token in (live.owner, live.reader, ""):
        data = live.gql(query, token, id=live.author)
        assert data["profile"] == {
            "id": live.author,
            "displayName": "Minh",
            "bio": "private" if token == live.owner else None,
            "visibleFields": ["displayName"],
        }
        posts = [e["node"] for e in data["profilePosts"]["edges"]]
        assert {"postId": post, "authorId": live.author} in posts
        assert all(p["authorId"] == live.author for p in posts)
    assert live.gql(query, live.reader, id=live.viewer)["profilePosts"]["edges"] == []


def test_discovery_through_router(live: Scenario) -> None:
    data = live.gql("""{randomDish{state} nearbyPlaces{usedDefaultLocation}
                     trending{edges{node{id}}} search(query:"pho"){edges{node{type}}}}""")
    assert data["nearbyPlaces"]["usedDefaultLocation"] is True
    assert data["randomDish"]["state"]
    assert live.gql("{assistantSessions{edges{node{id}}}}", live.reader)["assistantSessions"] == {
        "edges": []
    }
    ask = 'mutation{askAssistant(input:{message:"Gợi ý món"}){sessionId}}'
    assert live.request(ask)["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    assert (
        live.request(ask, live.reader)["errors"][0]["extensions"]["code"]
        == "INTEGRATION_UNAVAILABLE"
    )


def test_guest_and_member_feed_pagination(live: Scenario) -> None:
    """#88: exercise a real published ranking and both directions of blocking."""
    mutation = "mutation($i:CreatePostInput!){createPost(input:$i){id}}"
    posts = [
        int(
            live.gql(mutation, live.owner, i={"dishName": "Phở QA", "caption": f"QA88-{i}"})[
                "createPost"
            ]["id"]
        )
        for i in range(21)
    ]
    eventually(
        lambda: live.db.execute(
            "SELECT count(*) FROM discovery.search_documents WHERE post_id = ANY(%s)", (posts,)
        ).fetchone()
        == (21,)
    )
    live.cluster.run(
        "exec", "-T", "discovery", "python", "-m", "tomateto.services.discovery.worker", "--once"
    )
    query = """query($mode:FeedMode!, $after:Cursor) {
        feed(mode:$mode,page:{first:10,after:$after}){
            edges{node{id}} pageInfo{endCursor hasNextPage}
        }
    }"""
    for token in ("", live.reader):
        for mode in ("LATEST", "TRENDING"):
            cursor = None
            seen: set[str] = set()
            runs: set[int] = set()
            for _ in range(2):
                page = live.gql(query, token, mode=mode, after=cursor)["feed"]
                assert len(page["edges"]) == 10 and page["pageInfo"]["hasNextPage"]
                seen.update(edge["node"]["id"] for edge in page["edges"])
                cursor = page["pageInfo"]["endCursor"]
                if mode == "TRENDING":
                    viewer = live.viewer if token else None
                    key = CursorCodec().decode(cursor, "TRENDING", scope=f"trending-posts:{viewer}")
                    assert isinstance(key, TrendingCursor)
                    runs.add(key.run_id)
            assert len(seen) == 20
            if mode == "TRENDING":
                assert len(runs) == 1
    for pair in [(live.viewer, live.author), (live.author, live.viewer)]:
        live.db.execute("INSERT INTO social.user_blocks(blocker_id,blocked_id) VALUES(%s,%s)", pair)
        live.redis.delete(f"blocks:{live.viewer}")
        try:
            for mode in ("TRENDING", "LATEST"):
                assert not live.gql(query, live.reader, mode=mode)["feed"]["edges"]
                assert live.gql(query, mode=mode)["feed"]["edges"]
        finally:
            live.db.execute(
                "DELETE FROM social.user_blocks WHERE blocker_id=%s AND blocked_id=%s", pair
            )
            live.redis.delete(f"blocks:{live.viewer}")


def test_like_trace(live: Scenario) -> None:
    post = live.post()
    before = live.gql(UNREAD, live.owner)["unreadNotificationCount"]
    event_id = live.like(post)
    rid = live.last_request_id
    eventually(lambda: live.notifications(post) == 1)
    assert live.gql(UNREAD, live.owner)["unreadNotificationCount"] == before + 1
    stream = stream_name_for("PostLiked")
    sid = next(
        mid for mid, row in live.messages(stream) if json.loads(row["event"])["id"] == event_id
    )
    logs = live.cluster.run(
        "logs",
        "--no-log-prefix",
        "--no-color",
        "edge-proxy",
        "apollo-router",
        "social",
        "social-relay",
        "notification-consumers",
    )
    records = [
        json.loads(line)
        for line in logs.splitlines()
        if line.startswith("{") and (rid in line or event_id in line)
    ]
    steps = {r["step"]: r for r in records if "step" in r}
    router = next(r for r in records if r.get("message") == f"sc.router.forward {rid}")
    assert steps["edge.forward"]["request_id"] == rid
    assert steps["social.committed"]["request_id"] == rid
    assert steps["social.committed"]["event_id"] == event_id
    for step in ("relay.published", "notification.acked"):
        assert steps[step]["event_id"] == event_id and steps[step]["stream_id"] == sid
    steps["router.forward"] = {"at": router["timestamp"], "trace_id": router["trace_id"]}
    steps["redis.xadd"] = {
        "at": datetime.fromtimestamp(int(sid.split("-")[0]) / 1000, UTC).isoformat()
    }
    if target := os.getenv("SC_TRACE_FILE"):
        Path(target).write_text(json.dumps(steps, indent=2) + "\n", encoding="utf8")
