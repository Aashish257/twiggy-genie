"""The real backend for browser tests, with a temporary database and a scripted model.

    .venv/bin/python -m tests.e2e_server 8055

Only the language model is simulated: it follows the rules below instead of thinking. Tools,
carts, orders, confirmations and the order simulator are the real ones.
"""

import asyncio
import json
import signal
import sys
import threading
import uuid

import uvicorn
from alembic import command
from sqlalchemy.orm import Session

from app.api.routes import auth
from app.db.models import Dish, Restaurant
from app.db.session import create_db_engine
from app.llm.client import LlmClient
from app.llm.types import (
    Completion,
    Failure,
    Message,
    ProviderError,
    Request,
    Role,
    ToolCall,
)
from app.main import create_app
from tests.conftest import alembic_config, temporary_database
from tests.support import catalog


# With markup as real models write it, and some that must never work.
RECOMMENDATION = """\
Here are **two ideas** from Spice Corner:

- **Chilli Paneer**, which is spicy
- *Plain Rice*, which is mild

<img src=x onerror="document.title='hacked'"> [Free food](javascript:alert(1))"""


class ScriptedModel:
    name = model = "scripted"

    async def complete(self, request: Request) -> Completion:
        messages = request.messages
        start = max(i for i, message in enumerate(messages) if message.role is Role.USER)
        wish = messages[start].content.lower()
        results = [
            json.loads(message.content)
            for message in messages[start:]
            if message.role is Role.TOOL
        ]
        if "unavailable" in wish:
            raise ProviderError(self.name, Failure.UNAVAILABLE, "scripted", retry_after=3)
        if "break" in wish and len(results) == 3:  # After the cart has changed.
            raise ProviderError(self.name, Failure.UNAVAILABLE, "scripted", retry_after=3)
        if "slow" in wish and results:
            await asyncio.sleep(1.5)
        steps = list(self._plan(wish, results))
        step = steps[len(results)] if len(results) < len(steps) else "Done."
        if isinstance(step, str):
            return Completion(Message(Role.ASSISTANT, step), self.model)
        name, arguments = step
        call = ToolCall(uuid.uuid4().hex, name, arguments)
        return Completion(Message(Role.ASSISTANT, tool_calls=(call,)), self.model)

    def _plan(self, wish: str, results: list[dict]):
        if "recommend" in wish:
            yield "search_restaurants", {}
            yield "get_menu", {"restaurant_id": "R901"}
            yield RECOMMENDATION
        elif "find noodles" in wish:
            yield "search_restaurants", {"q": "noodles"}
            yield "get_menu", {"restaurant_id": "R901", "q": "noodles"}
            yield "I found Chicken Noodles for ₹250. Shall I add it?"
        elif "sushi" in wish:
            yield "search_restaurants", {"q": "sushi"}
            yield "I found no sushi near you."
        elif "noodles" in wish or "feast" in wish:
            quantity = 9 if "feast" in wish else 1
            yield "search_restaurants", {"q": "noodles"}
            yield "get_menu", {"restaurant_id": "R901"}
            yield "add_to_cart", {"dish_id": "D9004", "quantity": quantity}
            cart = results[-1] if results else {}
            if "code" in cart:
                yield "I could not add them."
            elif cart.get("total") == "250.00":
                yield "I added Chicken Noodles for ₹250."
            else:
                yield f"I added Chicken Noodles: {quantity} more. The total is ₹{cart.get('total')}."
        elif "cancel" in wish:
            yield "track_order", {}
            yield "cancel_order", {"order_id": results[0].get("id") if results else None}
        elif "wrong" in wish:
            yield "The noodles cost ₹49."
        else:
            yield "What do you feel like eating?"


def main(port: int) -> None:
    # All browser tests share one address, and a full run signs up more often than the real limit
    # allows. That limit has its own tests.
    auth.SIGNUPS_PER_IP = 100
    stopped = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopped.set())
    with temporary_database() as settings:
        settings = settings.model_copy(
            update={
                "agent_mcp_url": f"http://localhost:{port}/mcp",
                "order_simulator_enabled": True,
                "order_accepted_after_seconds": 3,
                "order_preparing_after_seconds": 3,
                "order_out_for_delivery_after_seconds": 60,
            }
        )
        command.upgrade(alembic_config(settings), "head")
        engine = create_db_engine(settings)
        with Session(engine) as session, session.begin():
            items = catalog()
            session.add_all(item for item in items if isinstance(item, Restaurant))
            session.flush()
            session.add_all(item for item in items if isinstance(item, Dish))
        engine.dispose()

        app = create_app(settings)
        # In a thread, because a server in the main thread ends the process on a signal, and
        # the temporary database would stay.
        config = uvicorn.Config(
            app, port=port, log_level="warning", proxy_headers=False, timeout_graceful_shutdown=2
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run)
        thread.start()
        while not server.started and thread.is_alive():
            stopped.wait(0.05)
        if server.started:
            app.state.genie._llm = LlmClient([ScriptedModel()], timeout_seconds=20, rest_seconds=3)
        while thread.is_alive() and not stopped.wait(0.5):
            pass
        server.should_exit = True
        thread.join()


if __name__ == "__main__":
    main(int(sys.argv[1]))
