import pytest
from fastapi.testclient import TestClient


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_rejects_other_methods(client: TestClient) -> None:
    assert client.post("/api/health").status_code == 405


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("http://frontend.test", "http://frontend.test"),
        ("http://untrusted.test", None),
    ],
)
def test_cors_only_allows_configured_origins(
    client: TestClient, origin: str, expected: str | None
) -> None:
    response = client.get("/api/health", headers={"Origin": origin})

    assert response.headers.get("access-control-allow-origin") == expected
