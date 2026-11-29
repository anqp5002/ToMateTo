"""Smoke test `/health`: phải 200 và KHÔNG chạm CSDL."""

from fastapi.testclient import TestClient

from tomateto.main import app

client = TestClient(app)


def test_health_returns_ok_without_db() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
