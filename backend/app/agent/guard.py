"""Rules that hold whatever the model decides. The model only suggests tool calls."""

import json
from typing import Any

from app.agent.conversation import Conversation
from app.agent.tools import ToolResult, refusal
from app.llm.types import ToolCall
from app.refusals import Code

# Until code can check that the user approved an order, no order is placed at all.
BLOCKED_TOOLS = frozenset({"place_order"})
FILTERED_TOOLS = frozenset({"search_restaurants", "get_menu"})
MAX_TOOL_CALLS = 12


class Guard:
    """Checks the tool calls of one turn."""

    def __init__(self, conversation: Conversation, changing_tools: frozenset[str]) -> None:
        self._conversation = conversation
        self._changing = changing_tools
        self._count = 0
        self._changes_done: set[str] = set()
        self._reads_done: set[str] = set()

    def check(self, call: ToolCall) -> ToolResult | None:
        """Return a refusal, or None if the call may run."""
        self._count += 1
        if call.name in BLOCKED_TOOLS:
            return refusal(
                Code.ORDERING_DISABLED,
                "Genie cannot place orders yet. Nothing was ordered. Tell the user so",
            )
        if self._count > MAX_TOOL_CALLS:
            return refusal(Code.TOO_MANY_CALLS, "Stop using tools, and answer the user now")
        if _key(call) in self._changes_done | self._reads_done:
            return refusal(
                Code.REPEATED_CALL, "You already did exactly this. Use the earlier result"
            )
        if (
            call.name == "add_to_cart"
            and call.arguments.get("action", "add") == "add"
            and call.arguments.get("dish_id") not in self._conversation.seen_dishes
        ):
            return refusal(
                Code.DISH_NOT_SEEN,
                "Find this dish with get_menu first, so that the current restrictions are"
                " applied. For a dish that is already in the cart, use set",
            )
        return None

    def complete_arguments(self, call: ToolCall) -> dict[str, Any]:
        """Add the restrictions from earlier in the conversation, if the model left them out."""
        arguments = dict(call.arguments)
        if call.name not in FILTERED_TOOLS:
            return arguments
        given = arguments.get("allergens") or []
        if self._conversation.allergens and isinstance(given, list):
            arguments["allergens"] = [*given, *sorted(self._conversation.allergens - {*given})]
        if self._conversation.diet and not arguments.get("diet"):
            arguments["diet"] = self._conversation.diet
        return arguments

    def record(self, call: ToolCall, arguments: dict[str, Any], result: ToolResult) -> None:
        """Remember what a call that ran has shown or changed."""
        if result.data is None:
            return
        if call.name in self._changing:
            self._changes_done.add(_key(call))
            self._reads_done.clear()  # They may give another answer now.
        else:
            self._reads_done.add(_key(call))
        if call.name in FILTERED_TOOLS:
            self._remember_restrictions(arguments, result.data)
        if call.name == "get_menu":
            self._conversation.seen_dishes |= {dish["id"] for dish in result.data["dishes"]}

    def _remember_restrictions(self, arguments: dict[str, Any], data: dict[str, Any]) -> None:
        conversation = self._conversation
        before = (set(conversation.allergens), conversation.diet)
        if arguments.get("allergens"):
            # From the result, where "peanuts" has become "peanut".
            conversation.allergens |= set(data["restrictions"]["allergens"])
        conversation.diet = arguments.get("diet") or conversation.diet
        if before != (conversation.allergens, conversation.diet):
            conversation.seen_dishes.clear()  # They were shown under weaker restrictions.


def _key(call: ToolCall) -> str:
    return json.dumps([call.name, call.arguments], sort_keys=True)
