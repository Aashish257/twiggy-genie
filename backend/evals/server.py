"""The real application on a free port, with a temporary database that has the full catalog.

Only two things differ from production: the database is thrown away afterwards, and every
request to the language model is measured on its way.
"""

import asyncio
import logging
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.db.models import Cart, CartItem, Dish, Order
from app.db.seed import DEFAULT_DATA_DIR, load_catalog, seed_catalog
from app.db.session import create_db_engine
from app.llm.client import LlmClient, NoAnswerError
from app.llm.types import Reply
from app.main import create_app

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
START_SECONDS = 30


@dataclass
class ModelCall:
    """One request to a language model, whether or not it was answered."""

    latency_ms: int
    provider: str | None = None
    model: str | None = None
    input_tokens: int | None = None  # None if the provider did not say.
    output_tokens: int | None = None
    cost_usd: str | None = None  # On a paid plan. Free plans charge nothing.
    failures: list[str] = field(default_factory=list)  # Such as "rate_limited".
    failure_details: list[str] = field(default_factory=list)


class MeteredClient:
    """Passes every request on unchanged, and writes down what it took."""

    def __init__(self, client: LlmClient) -> None:
        self._client = client
        self.calls: list[ModelCall] = []
        self.started_at: list[float] = []

    async def complete(self, *args: Any, **options: Any) -> Reply:
        started = time.monotonic()
        self.started_at.append(started)
        call = ModelCall(0)
        self.calls.append(call)
        try:
            reply = await self._client.complete(*args, **options)
        except NoAnswerError as error:
            call.failures = [str(failure.failure) for failure in error.failures] or ["resting"]
            call.failure_details = [str(failure) for failure in error.failures]
            raise
        except asyncio.CancelledError:
            call.failures = ["cancelled"]  # The turn took too long.
            raise
        finally:
            call.latency_ms = round((time.monotonic() - started) * 1000)
        call.provider, call.model = reply.provider, reply.model
        call.failures = [str(failure.failure) for failure in reply.failures]
        call.failure_details = [str(failure) for failure in reply.failures]
        if reply.usage is not None:
            call.input_tokens = reply.usage.input_tokens
            call.output_tokens = reply.usage.output_tokens
        if reply.estimated_cost_usd is not None:
            call.cost_usd = str(reply.estimated_cost_usd)
        return reply

    def take(self) -> list[dict[str, Any]]:
        """Return the calls since the last time."""
        calls, self.calls = self.calls, []
        return [asdict(call) for call in calls]


@dataclass
class RunningServer:
    app: FastAPI
    url: str
    meter: MeteredClient

    def read_cart(self, user_id: uuid.UUID) -> dict[str, Any]:
        """The cart as PostgreSQL has it, without going through the API."""
        with Session(self.app.state.db_engine) as session:
            rows = session.execute(
                select(CartItem.dish_id, CartItem.quantity, Dish.price)
                .join(Cart, Cart.id == CartItem.cart_id)
                .join(Dish, Dish.id == CartItem.dish_id)
                .where(Cart.user_id == user_id)
                .order_by(CartItem.dish_id)
            ).all()
        return {
            "items": [
                {"dish_id": row.dish_id, "quantity": row.quantity, "unit_price": str(row.price)}
                for row in rows
            ],
            "total": str(sum((row.price * row.quantity for row in rows), start=0)),
        }

    def read_orders(self, user_id: uuid.UUID) -> list[dict[str, Any]]:
        with Session(self.app.state.db_engine) as session:
            orders = session.scalars(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.created_at)
                .options(selectinload(Order.items))
            ).all()
            return [
                {
                    "restaurant_id": order.restaurant_id,
                    "status": str(order.status),
                    "delivery_address": order.delivery_address,
                    "delivery_city": order.delivery_city,
                    "items": [
                        {
                            "dish_id": item.dish_id,
                            "quantity": item.quantity,
                            "unit_price": str(item.unit_price),
                        }
                        for item in order.items
                    ],
                    "total": str(sum(item.unit_price * item.quantity for item in order.items)),
                }
                for order in orders
            ]


@contextmanager
def temporary_database(configured: Settings) -> Iterator[Settings]:
    """An empty database on the configured server, which is dropped afterwards."""
    name = f"twiggy_eval_{uuid.uuid4().hex}"
    server = create_db_engine(configured).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with server.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
        try:
            yield configured.model_copy(update={"postgres_db": name})
        finally:
            with server.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    finally:
        server.dispose()


def _prepare(settings: Settings) -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    config.attributes["settings"] = settings
    command.upgrade(config, "head")
    engine = create_db_engine(settings)
    with Session(engine) as session, session.begin():
        seed_catalog(session, load_catalog(DEFAULT_DATA_DIR))
    engine.dispose()


@contextmanager
def running_server(
    configured: Settings, create_client: Callable[[], LlmClient] | None = None
) -> Iterator[RunningServer]:
    """Start the app. create_client replaces the language model, for runs without one."""
    with temporary_database(configured) as settings:
        _prepare(settings)
        listener = socket.create_server(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        # The app's own address, so that Genie uses the tools of this server.
        app = create_app(settings.model_copy(update={"agent_mcp_url": f"{url}/mcp"}))
        server = uvicorn.Server(
            uvicorn.Config(
                app, log_config=None, proxy_headers=False, timeout_graceful_shutdown=5
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + START_SECONDS
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("The server did not start")
                time.sleep(0.05)
            genie = app.state.genie
            meter = MeteredClient(create_client() if create_client else genie._llm)
            genie._llm = meter
            yield RunningServer(app, url, meter)
        finally:
            server.should_exit = True
            thread.join(timeout=30)
            listener.close()


def quiet_logs() -> None:
    """Requests are reported per case, so the logs of the app only show real problems."""
    logging.basicConfig(level=logging.WARNING, format="  %(levelname)s %(name)s: %(message)s")
    # Failed attempts are part of the reports.
    logging.getLogger("app.llm.client").setLevel(logging.ERROR)
