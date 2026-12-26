"""Connects to the MCP server as one user, and runs its tools."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Tool as McpTool

from app.llm.types import Tool
from app.refusals import Code

logger = logging.getLogger(__name__)


# The model does not need these, so they are not sent to its provider.
_PRIVATE = frozenset({"delivery", "confirmation_id", "expires_at"})


class ToolsUnavailableError(Exception):
    """The MCP server cannot be reached, or does not accept the token."""


@dataclass(frozen=True)
class ToolResult:
    text: str  # JSON, for the model. Without private data.
    code: str | None = None  # Why it did not work, or None if it did.
    data: dict[str, Any] | None = None  # The whole result, if it worked. Only for code.


def to_json(data: Any) -> str:
    return json.dumps(data, separators=(",", ":"))


def _without_private(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _without_private(value) for k, value in data.items() if k not in _PRIVATE}
    if isinstance(data, list):
        return [_without_private(item) for item in data]
    return data


def refusal(code: Code, message: str) -> ToolResult:
    return ToolResult(json.dumps({"code": code, "message": message}), code)


class McpTools:
    """The tools of the MCP server, for the user whose token was used to connect."""

    def __init__(self, client: Client, tools: list[McpTool]) -> None:
        self._client = client
        self.instructions = client.instructions or ""
        self.all = tuple(
            Tool(tool.name, tool.description or "", tool.input_schema) for tool in tools
        )
        # The tools whose effect matters if they run twice, according to the server.
        self.changing = frozenset(
            tool.name for tool in tools if tool.annotations and tool.annotations.destructive_hint
        )

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Run a tool. Failures are returned, so that the model can react to them."""
        try:
            result = await self._client.call_tool(name, arguments)
        except Exception as error:
            # Only the kind of error, because its text could contain personal data.
            logger.warning("Tool %s failed: %s", name, type(error).__name__)
            return _failed()
        if not result.is_error:
            data = result.structured_content
            return ToolResult(to_json(_without_private(data)), data=data)
        text = result.content[0].text
        try:
            return ToolResult(text, json.loads(text)["code"])
        except (ValueError, KeyError, TypeError):
            return _failed()  # The tool crashed, so there is no code.


def _failed() -> ToolResult:
    return refusal(
        Code.TOOL_FAILED,
        "It is not known whether this worked. Check with view_cart or track_order before"
        " trying again, and tell the user about the problem",
    )


@asynccontextmanager
async def connect_tools(
    url: str, token: str, transport: httpx2.AsyncBaseTransport | None = None
) -> AsyncIterator[McpTools]:
    """Connect and discover the tools. Tests pass a transport to stay off the network."""
    headers = {"Authorization": f"Bearer {token}"}
    is_connected = False
    try:
        async with (
            httpx2.AsyncClient(headers=headers, transport=transport, timeout=30) as http,
            Client(
                streamable_http_client(url, http_client=http, keep_open_on_network_error=True)
            ) as client,
        ):
            tools = (await client.list_tools()).tools
            is_connected = True
            yield McpTools(client, tools)
    except Exception as error:
        if is_connected:
            raise  # Not about connecting.
        raise ToolsUnavailableError(type(error).__name__) from None
