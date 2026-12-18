"""Exercise the live Discovery HTTP service inside the dedicated test stack."""

import os
from datetime import UTC, datetime, timedelta
from math import ceil
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx
import redis
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from tomateto.service_kit.principal import Principal, sign
from tomateto.service_kit.run_relay import build_schema_session_factory
from tomateto.services.discovery.app import create_app
from tomateto.services.discovery.business.trending_service import TrendingService
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion

SAMPLES = 100
VIEWER = 101
SEARCH = '{search(query: "bun bo") {edges {node {dish {name}}}}}'
TRENDING = "{trending {state edges {node {name}}}}"
ASK = 'mutation {askAssistant(input:{message:"Gợi ý món ăn"}) {message {status content}}}'


def benchmark_app() -> FastAPI:
    """Keep storage, HTTP, auth and application code real, replacing the external AI only."""
    if make_url(os.environ["DATABASE_URL"]).database != "discovery_b_test":
        raise RuntimeError("The benchmark provider requires an isolated test database.")
    completion = AiCompletion("Đề xuất", post_ids=(100,), draft={"dishName": "Bún bò 100"})
    return create_app(ai_provider=AiAdapterFake(completion))


def seed(session: Session) -> None:
    assert session.scalar(text("SELECT current_user")) == "svc_discovery"
    assert not session.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user"))
    assert session.scalar(text("SELECT current_schema()")) == "discovery"
    assert session.scalar(text("SELECT count(*) FROM search_documents")) == 0
    repo = ReadModelRepository(session)
    at = datetime.now(UTC) - timedelta(minutes=5)
    repo.upsert_restaurant(1, "Quán A", None, 21.0285, 105.8542, updated_at=at)
    for i in range(1, 101):
        name = f"Bún bò {i}"
        repo.upsert_dish(i, name, updated_at=at)
        repo.upsert_search_document(
            post_id=i,
            author_id=102,
            dish_id=i,
            dish_name=name,
            caption=name,
            tags=[],
            restaurant_id=1,
            restaurant_name="Quán A",
            first_image_url=None,
            is_hidden=False,
            created_at=at,
            updated_at=at,
        )
    repo.upsert_dish(201, "Phở gà", updated_at=at)
    session.execute(text("UPDATE rm_dishes SET is_seed=true WHERE id=201"))
    session.commit()


def query(client: httpx.Client, document: str) -> dict[str, Any]:
    response = client.post("/graphql", json={"query": document})
    response.raise_for_status()
    body = response.json()
    assert not body.get("errors"), body
    data: dict[str, Any] = body["data"]
    return data


def measure(client: httpx.Client, operation: str, document: str) -> None:
    times = []
    for i in range(SAMPLES + 1):
        start = perf_counter()
        data = query(client, document)[operation]
        elapsed = (perf_counter() - start) * 1000
        if operation == "askAssistant":
            assert data["message"]["status"] == "OK" and "Bún bò 100" in data["message"]["content"]
        else:
            assert data["edges"] and data.get("state", "READY") == "READY"
        if i:
            times.append(elapsed)
    times.sort()
    p95 = times[ceil(SAMPLES * 0.95) - 1]
    print(f"{operation}: {SAMPLES} samples, p95={p95:.2f} ms", flush=True)


def main() -> None:
    if make_url(os.environ["DATABASE_URL"]).database != "discovery_b_test":
        raise RuntimeError("Run with scripts/check_discovery_container.py on a fresh test DB.")
    engine, factory = build_schema_session_factory(schema="discovery")
    with factory() as session:
        seed(session)
    with redis.Redis.from_url(os.environ["REDIS_URL"]) as cache:
        cache.set(f"blocks:{VIEWER}", "[]", ex=600)
    principal = Principal(user_id=VIEWER, jti=uuid4(), version=1)
    signed = sign(principal, os.environ["INTERNAL_PRINCIPAL_KEY"].encode())
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as client:
        assert client.get("/health").json()["service"] == "discovery"
        data = query(
            client,
            """{
          trending {state} randomDish {dish {name}}
          nearbyPlaces {places {name} usedDefaultLocation}
        }""",
        )
        assert data["trending"]["state"] == "WAITING"
        assert data["randomDish"]["dish"]["name"] == "Phở gà"
        assert data["nearbyPlaces"]["places"] == [{"name": "Quán A"}]
        with factory() as session:
            TrendingService(session).refresh_trending_snapshot(datetime.now(UTC))
        client.headers["x-principal"] = signed
        measure(client, "search", SEARCH)
        measure(client, "trending", TRENDING)
        measure(client, "askAssistant", ASK)
        draft = query(client, 'mutation {askAssistant(input:{message:"Món ngon"}) {message {id}}}')
        message_id = int(draft["askAssistant"]["message"]["id"])
        document = f'mutation {{useAssistantDraft(messageId:"{message_id}") {{dishName}}}}'
        assert query(client, document)["useAssistantDraft"]["dishName"] == "Bún bò 100"
    engine.dispose()


if __name__ == "__main__":
    main()
