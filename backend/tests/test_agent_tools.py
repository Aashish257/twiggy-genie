"""Genie's connection to the real MCP server, over its whole HTTP protocol but in memory."""

import asyncio
import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.agent.tools import ToolResult, ToolsUnavailableError, connect_tools
from tests.support import Assistant

pytestmark = pytest.mark.integration

URL = "http://localhost:8000/mcp"
TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def run(api: TestClient, use, token: str, transport=None):
    """Connect in the event loop of the app, and return what use(tools) returns."""

    async def connected():
        async with connect_tools(URL, token, transport or httpx2.ASGITransport(api.app)) as tools:
            return await use(tools)

    return api.portal.call(connected)


def test_all_eight_tools_are_discovered(api: TestClient) -> None:
    async def look(tools):
        return tools

    tools = run(api, look, Assistant(api).token)

    assert {tool.name for tool in tools.all} == TOOLS
    assert all(tool.description and tool.parameters["type"] == "object" for tool in tools.all)
    assert tools.changing == {"add_to_cart", "place_order", "cancel_order"}
    assert "search_restaurants" in tools.instructions


@pytest.mark.usefixtures("saved_catalog")
def test_all_eight_tools_run_as_the_user(api: TestClient) -> None:
    user = Assistant(api)

    async def order(tools):
        found = await tools.call("search_restaurants", {"q": "noodles"})
        assert [item["id"] for item in found.data["restaurants"]] == ["R901"]
        menu = await tools.call("get_menu", {"restaurant_id": "R901"})
        assert "D9004" in [dish["id"] for dish in menu.data["dishes"]]
        await tools.call("add_to_cart", {"dish_id": "D9004", "quantity": 2})
        cart = await tools.call("view_cart", {})
        assert cart.data["total"] == "500.00"
        preview = await tools.call("preview_order", {})
        confirmation = {"confirmation_id": preview.data["confirmation_id"]}
        placed = await tools.call("place_order", confirmation)
        assert placed.data["result"] == "placed"
        order_id = placed.data["order"]["id"]
        tracked = await tools.call("track_order", {})
        assert tracked.data["id"] == order_id
        return await tools.call("cancel_order", {"order_id": order_id})

    cancelled = run(api, order, user.token)

    assert cancelled.code is None and cancelled.data["status"] == "cancelled"
    # The model gets everything but the address.
    shown = json.loads(cancelled.text)
    assert shown == {key: value for key, value in cancelled.data.items() if key != "delivery"}
    assert "address" in cancelled.data["delivery"]
    assert user.cart()["items"] == []


@pytest.mark.usefixtures("saved_catalog")
def test_refusals_keep_their_code(api: TestClient) -> None:
    async def refused(tools) -> list[ToolResult]:
        return [
            await tools.call("preview_order", {}),
            await tools.call("add_to_cart", {"dish_id": "D9006"}),
            await tools.call("get_menu", {"restaurant_id": "R999"}),
            await tools.call("get_menu", {"restaurant": "R901"}),
        ]

    results = run(api, refused, Assistant(api, allergens=["shellfish"]).token)

    codes = ["cart_empty", "dish_not_allowed", "restaurant_not_found", "invalid_arguments"]
    assert [result.code for result in results] == codes
    assert all(result.data is None for result in results)
    assert all(set(json.loads(result.text)) == {"code", "message"} for result in results)


def test_a_wrong_token_is_refused_without_showing_it(api: TestClient) -> None:
    async def never(tools):
        raise AssertionError("It must not connect")

    with pytest.raises(ToolsUnavailableError) as caught:
        run(api, never, "wrong-token")

    assert "wrong-token" not in str(caught.value)


def test_an_unreachable_server_is_reported() -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    async def connect() -> None:
        async with connect_tools(URL, "token", httpx2.MockTransport(fail)):
            raise AssertionError("It must not connect")

    with pytest.raises(ToolsUnavailableError):
        asyncio.run(connect())


@pytest.mark.parametrize("problem", ["connection lost", "HTTP 500", "crash"])
def test_a_failure_while_a_tool_runs_is_returned(api: TestClient, problem, monkeypatch) -> None:
    class Unreliable(httpx2.ASGITransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if json.loads(await request.aread()).get("method") == "tools/call":
                if problem == "connection lost":
                    raise httpx2.ReadError("private detail")
                if problem == "HTTP 500":
                    return httpx2.Response(500, request=request)
            return await super().handle_async_request(request)

    if problem == "crash":
        monkeypatch.setattr("app.cart.get_cart", lambda *_: 1 / 0)

    async def use(tools) -> list[ToolResult]:
        return [await tools.call("view_cart", {}), await tools.call("view_cart", {})]

    results = run(api, use, Assistant(api).token, Unreliable(api.app))

    # The second call proves that the connection is still open.
    assert [result.code for result in results] == ["tool_failed", "tool_failed"]
    assert "private" not in results[0].text and "ZeroDivision" not in results[0].text
