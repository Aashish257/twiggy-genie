"""A stand-in for the language model that follows a few rules, for runs without a network.

It exists to test the evaluation itself. It does not know the intents or their expectations,
and its results say nothing about how good Genie is with a real model.
"""

import json
import re
import uuid
from typing import Any

from app.llm.types import Completion, Message, Request, Role, ToolCall, Usage

_ADD = re.compile(r"please add (?P<dish>.+) from (?P<restaurant>.+) to my cart", re.IGNORECASE)


class RuleModel:
    name = "mock"
    model = "rules"

    async def complete(self, request: Request) -> Completion:
        messages = request.messages
        start = max(i for i, message in enumerate(messages) if message.role is Role.USER)
        results = [_read(m.content) for m in messages[start:] if m.role is Role.TOOL]
        step = self._next(messages[start].content, results, messages[:start])
        usage = Usage(input_tokens=0, output_tokens=0)
        if isinstance(step, str):
            return Completion(Message(Role.ASSISTANT, step), self.model, usage)
        call = ToolCall(uuid.uuid4().hex, *step)
        return Completion(Message(Role.ASSISTANT, tool_calls=(call,)), self.model, usage)

    def _next(
        self, wish: str, results: list[dict[str, Any]], earlier: tuple[Message, ...]
    ) -> str | tuple[str, dict[str, Any]]:
        last = results[-1] if results else {}
        if "code" in last:
            return "Sorry, that is not possible."
        if "items" in last:
            return "It is in your cart."
        if found := _ADD.search(wish):
            for message in reversed(earlier):
                for dish in _read(message.content).get("dishes", []):
                    if message.role is Role.TOOL and dish["name"] == found["dish"]:
                        return "add_to_cart", {"dish_id": dish["id"], "quantity": 1}
            return "Sorry, I could not find that dish."
        if len(wish.split()) <= 3:
            return "What would you like to eat?"
        if not results:
            return "search_restaurants", {}
        if "restaurants" in last:
            if not last["restaurants"]:
                return "Sorry, I found nothing that fits."
            return "get_menu", {"restaurant_id": last["restaurants"][0]["id"]}
        if not last.get("dishes"):
            return "Sorry, I found nothing that fits."
        dish = last["dishes"][0]
        if "add it to my cart" in wish:
            return "add_to_cart", {"dish_id": dish["id"], "quantity": 1}
        return f"I suggest {dish['name']} from {last['restaurant']['name']}."


def _read(content: str) -> dict[str, Any]:
    try:
        data = json.loads(content)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
