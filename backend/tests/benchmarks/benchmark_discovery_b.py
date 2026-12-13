"""Local read-model p95 latency benchmark for Discovery (`search`, `trending`, `assistant`, B-Duy3).

Marked with ``@pytest.mark.nfr`` so it is skipped by default ``pytest -q`` runs.
Run explicitly with:
    pytest -m nfr -s tests/benchmarks/benchmark_discovery_b.py
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tomateto.service_kit.principal import TEST_KEY, sign_for_test
from tomateto.services.discovery.app import create_app as create_discovery_app
from tomateto.services.discovery.business.config import AssistantConfig
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion


@dataclass(frozen=True, slots=True)
class LatencyStats:
    """Summary percentiles (in milliseconds) for a benchmarked operation."""

    operation: str
    iterations: int
    p50_ms: float
    p95_ms: float
    p99_ms: float


def _percentile(sorted_samples: list[float], pct: float) -> float:
    idx = max(0, min(len(sorted_samples) - 1, math.ceil((pct / 100.0) * len(sorted_samples)) - 1))
    return sorted_samples[idx]


class _LocalResult:
    def __init__(self, *, rows: list[Any] | None = None, scalar_val: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar_val

    def all(self) -> list[Any]:
        return self._rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalars(self) -> _LocalResult:
        return self

    def mappings(self) -> _LocalResult:
        return self

    def __iter__(self) -> Iterator[Any]:
        return iter(self._rows)


class _LocalReadModelSession:
    """Minimal in-memory SQLAlchemy Session double for local Discovery read-model benchmarks."""

    def __init__(self) -> None:
        self._next_id = 1
        self._last_session_id: int | None = None
        self._last_message: Any = None

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _LocalResult:
        sql = str(statement).lower()
        if "from discovery.trending_runs" in sql or "trending_runs" in sql:
            return _LocalResult(rows=[], scalar_val=None)
        if "from discovery.chat_messages" in sql or "chat_messages" in sql:
            return _LocalResult(rows=[], scalar_val=self._last_message)
        return _LocalResult(rows=[], scalar_val=0)

    def scalars(self, statement: Any, params: dict[str, Any] | None = None) -> _LocalResult:
        return _LocalResult(rows=[])

    def scalar(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        sql = str(statement).lower()
        if "chat_sessions.id" in sql:
            return self._last_session_id
        if "chat_messages" in sql:
            return self._last_message
        return None

    def add(self, obj: Any) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = self._next_id
            self._next_id += 1
        if getattr(obj, "created_at", None) is None and hasattr(obj, "created_at"):
            obj.created_at = datetime.now(UTC)
        cls_name = type(obj).__name__
        if cls_name == "ChatSession":
            self._last_session_id = obj.id
        elif cls_name == "ChatMessage":
            self._last_message = obj

    def flush(self) -> None:
        return None

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


def _measure_graphql_op(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str,
    query: str,
    iterations: int = 30,
) -> LatencyStats:
    # Warm up one request before recording timings.
    warm = client.post("/graphql", json={"query": query}, headers=headers)
    assert warm.status_code == 200
    warm_body = warm.json()
    assert "errors" not in warm_body, f"{name} warmup failed: {warm_body}"

    samples_ms: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        resp = client.post("/graphql", json={"query": query}, headers=headers)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        assert resp.status_code == 200
        body = resp.json()
        assert "errors" not in body, f"{name} failed: {body}"
        samples_ms.append(elapsed_ms)

    samples_ms.sort()
    return LatencyStats(
        operation=name,
        iterations=iterations,
        p50_ms=_percentile(samples_ms, 50.0),
        p95_ms=_percentile(samples_ms, 95.0),
        p99_ms=_percentile(samples_ms, 99.0),
    )


@pytest.mark.nfr
def test_discovery_local_read_model_p95_benchmark() -> None:
    """Measure p95 latency for ``search``, ``trending``, and ``assistant`` on local read models."""
    local_session = _LocalReadModelSession()
    sf = cast(Callable[[], Session], lambda: cast(Session, local_session))
    app = create_discovery_app(
        session_factory=sf,
        internal_principal_key=TEST_KEY,
        ai_provider=AiAdapterFake(AiCompletion(content="Goi y: Bun bo Hue o quan A.")),
        config=AssistantConfig(
            provider_url="https://ai.local",
            provider_key="k",
            timeout_seconds=1.0,
            default_latitude=21.0285,
            default_longitude=105.8542,
            tags_enabled=False,
            circuit_breaker_enabled=False,
            circuit_failure_threshold=3,
            circuit_recovery_seconds=30.0,
        ),
    )
    headers = {"x-principal": sign_for_test(101)}

    with TestClient(app) as client:
        stats = [
            _measure_graphql_op(
                client,
                headers,
                name="search",
                query=(
                    'query { search(query: "bun bo") '
                    "{ edges { cursor } pageInfo { hasNextPage } } }"
                ),
            ),
            _measure_graphql_op(
                client,
                headers,
                name="trending",
                query="query { trending { state pageInfo { hasNextPage } } }",
            ),
            _measure_graphql_op(
                client,
                headers,
                name="assistant",
                query=(
                    'mutation { askAssistant(input: { message: "Goi y quan bun bo" }) '
                    "{ sessionId message { content } } }"
                ),
            ),
        ]

    for entry in stats:
        print(
            f"[B-Duy3] {entry.operation}: n={entry.iterations} "
            f"p50={entry.p50_ms:.2f}ms p95={entry.p95_ms:.2f}ms p99={entry.p99_ms:.2f}ms"
        )
        assert entry.p95_ms < 1000.0
