"""The MCP server at /mcp: protocol, authentication and separation of users."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import anyio
import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tokens import create_access_token, read_access_token
from app.db.models import User
from app.main import create_app
from app.mcp_server import current_user_id

pytestmark = pytest.mark.integration

PROFILE = {"diet": "veg", "allergens": [], "city": "Pune"}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def evaluation_token(api: TestClient) -> str:
    return api.post("/api/eval/token", json=PROFILE).json()["token"]


def signup_token(api: TestClient) -> str:
    body = {"email": "alice@example.com", "password": "correct-password"}
    return api.post("/api/auth/signup", json=body).json()["access_token"]


def send(
    api: TestClient, authorization: str | None, body: dict = INITIALIZE, **headers: str
) -> Response:
    """Send one raw MCP message."""
    headers = {
        "Host": "localhost",
        "Accept": "application/json, text/event-stream",
        **headers,
    }
    if authorization is not None:
        headers["Authorization"] = authorization.encode("latin-1")
    return api.post("/mcp", json=body, headers=headers)


def assert_rejected(response: Response) -> None:
    assert response.status_code == 401, response.text
    assert response.headers["WWW-Authenticate"].startswith("Bearer")
    assert response.json() == {
        "error": "invalid_token",
        "error_description": "Authentication required",
    }


# Protocol


@pytest.mark.parametrize("get_token", [signup_token, evaluation_token])
def test_initialization_and_discovery(
    api: TestClient, get_token: Callable[[TestClient], str]
) -> None:
    authorization = f"Bearer {get_token(api)}"
    response = send(api, authorization)

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert "Mcp-Session-Id" not in response.headers  # Stateless.
    result = response.json()["result"]
    assert (result["protocolVersion"], result["serverInfo"]["name"]) == (
        "2025-11-25",
        "Twiggy Genie",
    )
    # A new request, which the server answers without remembering the first one.
    tools = send(api, authorization, LIST_TOOLS, **{"MCP-Protocol-Version": "2025-11-25"})
    assert tools.status_code == 200
    assert tools.json()["result"]["tools"] == []


# Authentication


@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer ", "Bearer not-a-token", "Bearer \xe9", "Basic YTpi"],
)
@pytest.mark.parametrize("body", [INITIALIZE, LIST_TOOLS])
def test_missing_or_malformed_tokens_are_rejected(
    api: TestClient, authorization: str | None, body: dict
) -> None:
    assert_rejected(send(api, authorization, body))


@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT"])
def test_other_methods_also_need_a_token(api: TestClient, method: str) -> None:
    assert_rejected(api.request(method, "/mcp", headers={"Host": "localhost"}))


def test_tampered_token_is_rejected(api: TestClient) -> None:
    header, _, signature = evaluation_token(api).split(".")
    other_payload = evaluation_token(api).split(".")[1]
    assert_rejected(send(api, f"Bearer {header}.{other_payload}.{signature}"))


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"jwt_expiry_minutes": -1}, id="expired"),
        pytest.param({"jwt_secret": SecretStr("x" * 32)}, id="signed with another secret"),
    ],
)
def test_expired_and_forged_tokens_are_rejected(
    api: TestClient, migrated_settings: Settings, change: dict[str, object]
) -> None:
    user_id = read_access_token(evaluation_token(api), migrated_settings)
    settings = migrated_settings.model_copy(update=change)
    assert_rejected(send(api, f"Bearer {create_access_token(user_id, settings)}"))


def test_deleted_user_is_rejected_on_the_next_request(api: TestClient) -> None:
    authorization = f"Bearer {evaluation_token(api)}"
    assert send(api, authorization).status_code == 200
    with Session(api.app.state.db_engine) as session:
        session.execute(delete(User))
        session.commit()
    assert_rejected(send(api, authorization))


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Host": "evil.example"}, 421),
        ({"Origin": "http://evil.example"}, 403),
        ({"Origin": "http://localhost:5173"}, 200),
        ({"Host": "localhost:8000"}, 200),
    ],
)
def test_hosts_and_origins(api: TestClient, headers: dict[str, str], status: int) -> None:
    assert send(api, f"Bearer {evaluation_token(api)}", **headers).status_code == status


# The SDK's own client, and the user inside a tool


@asynccontextmanager
async def running(app: FastAPI) -> AsyncIterator[Callable]:
    """Start the app, and return a function that connects a client with a given token."""

    @asynccontextmanager
    async def connect(token: str, mode: str = "auto") -> AsyncIterator[Client]:
        http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), headers={"Authorization": f"Bearer {token}"}
        )
        transport = streamable_http_client("http://localhost/mcp", http_client=http)
        async with http, Client(transport, mode=mode) as client:
            yield client

    async with app.router.lifespan_context(app):
        yield connect


@pytest.fixture
def app(migrated_settings: Settings) -> FastAPI:
    """An app with test-only tools that say who is calling."""
    app = create_app(migrated_settings)

    @app.state.mcp_server.tool()
    async def whoami() -> str:
        before = current_user_id()
        await anyio.sleep(0.05)  # Let the other requests run in between.
        assert current_user_id() == before
        return str(before)

    @app.state.mcp_server.tool()
    def whoami_in_a_thread() -> str:
        return str(current_user_id())

    return app


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_official_client(
    api: TestClient, app: FastAPI, migrated_settings: Settings, mode: str
) -> None:
    token = evaluation_token(api)

    async def main() -> None:
        async with running(app) as connect, connect(token, mode) as client:
            tools = (await client.list_tools()).tools
            assert [tool.name for tool in tools] == ["whoami", "whoami_in_a_thread"]
            for tool in tools:
                result = await client.call_tool(tool.name, {})
                assert result.content[0].text == str(read_access_token(token, migrated_settings))

    anyio.run(main)


@pytest.mark.parametrize("tool", ["whoami", "whoami_in_a_thread"])
def test_concurrent_requests_never_mix_up_users(
    api: TestClient, app: FastAPI, migrated_settings: Settings, tool: str
) -> None:
    tokens = [evaluation_token(api) for _ in range(8)]
    answers: list[tuple[str, str]] = []

    async def main() -> None:
        async with running(app) as connect:

            async def ask(token: str) -> None:
                async with connect(token) as client:
                    for _ in range(5):
                        result = await client.call_tool(tool, {})
                        answers.append((token, result.content[0].text))

            async with anyio.create_task_group() as group:
                for token in tokens:
                    group.start_soon(ask, token)

    anyio.run(main)
    assert len(answers) == 40
    for token, answer in answers:
        assert answer == str(read_access_token(token, migrated_settings))


def test_there_is_no_user_outside_a_request() -> None:
    with pytest.raises(RuntimeError, match="no authenticated MCP request"):
        current_user_id()


# The rest of the application


def test_rest_api_is_unchanged(api: TestClient) -> None:
    assert api.get("/api/health").json() == {"status": "ok"}
    assert api.get("/nowhere").json() == {"detail": "Not Found"}
    assert "/mcp" not in api.get("/openapi.json").json()["paths"]


def test_logging_of_the_program_is_left_alone(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    monkeypatch.setattr(logging, "basicConfig", lambda **options: calls.append(options))
    create_app(migrated_settings)
    assert calls == []
