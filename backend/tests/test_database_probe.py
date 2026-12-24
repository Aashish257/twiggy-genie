"""Tests against a server that accepts connections but never replies, like a frozen one."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
import pytest

from app.core.config import Settings
from app.db import health
from app.db.health import DatabaseProbe
from app.main import create_app

DEADLINE_SECONDS = 3


class SilentServer:
    def __init__(self) -> None:
        self.port = 0
        self.accepted = 0
        self.open = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepted += 1
        self.open += 1
        try:
            await reader.read()  # Returns only once the client disconnects.
        finally:
            self.open -= 1
            writer.close()

    def settings(self) -> Settings:
        return Settings(_env_file=None, postgres_host="127.0.0.1", postgres_port=self.port)

    async def wait_until(self, *, open_connections: int) -> None:
        async with asyncio.timeout(1):
            while self.open != open_connections:
                await asyncio.sleep(0.01)


@asynccontextmanager
async def silent_server() -> AsyncIterator[SilentServer]:
    state = SilentServer()
    server = await asyncio.start_server(state.handle, "127.0.0.1", 0)
    state.port = server.sockets[0].getsockname()[1]
    async with server:
        yield state


def test_concurrent_requests_meet_the_deadline_and_share_one_connection() -> None:
    async def scenario() -> None:
        async with silent_server() as server:
            transport = httpx2.ASGITransport(app=create_app(server.settings()))
            async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
                started = time.monotonic()
                pending = [
                    asyncio.create_task(client.get("/api/health/db")) for _ in range(100)
                ]
                await server.wait_until(open_connections=1)

                # The API stays responsive while every database check is waiting.
                api_started = time.monotonic()
                assert (await client.get("/api/health")).status_code == 200
                assert time.monotonic() - api_started < 0.5
                assert not any(task.done() for task in pending)

                responses = await asyncio.gather(*pending)
                elapsed = time.monotonic() - started

            assert elapsed < DEADLINE_SECONDS
            assert {response.status_code for response in responses} == {503}
            assert server.accepted == 1
            await server.wait_until(open_connections=0)

    asyncio.run(scenario())


def test_cancelled_caller_does_not_affect_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "PROBE_TIMEOUT_SECONDS", 0.3)

    async def scenario() -> None:
        async with silent_server() as server:
            probe = DatabaseProbe(server.settings())
            first = asyncio.create_task(probe.is_available())
            second = asyncio.create_task(probe.is_available())
            await server.wait_until(open_connections=1)
            first.cancel()

            assert await second is False
            assert first.cancelled()
            await server.wait_until(open_connections=0)

            # A finished attempt is not reused: the next check connects again.
            assert await probe.is_available() is False
            assert server.accepted == 2

    asyncio.run(scenario())
