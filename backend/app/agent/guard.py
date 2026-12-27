"""Rules that hold whatever the model decides. The model only suggests tool calls."""

import json
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

from app.agent.conversation import Conversation
from app.agent.limits import read_allergens
from app.agent.lookups import ENOUGH, KNOWN, NOTHING, Lookups
from app.agent.tools import McpTools, ToolResult, refusal, to_json
from app.llm.types import ToolCall
from app.refusals import Code

# Only code calls this, after the user has approved. The model is never offered it.
BLOCKED_TOOLS = frozenset({"place_order"})
FILTERED_TOOLS = frozenset({"search_restaurants", "get_menu"})
MAX_TOOL_CALLS = 12
MENU_PAGE = 50


class Guard:
    """Checks the tool calls of one turn."""

    def __init__(self, conversation: Conversation, changing_tools: frozenset[str]) -> None:
        self._conversation = conversation
        self._changing = changing_tools
        self._count = 0
        self._changes_done: set[str] = set()
        self._reads_done: set[str] = set()
        self._lookups = Lookups()
        self.must_answer = False  # The model was told to stop searching, and did not.

    @property
    def has_searched_enough(self) -> bool:
        return self._lookups.is_enough

    def check(self, call: ToolCall) -> ToolResult | None:
        """Return a refusal, or None if the call may run."""
        self._count += 1
        if call.name in BLOCKED_TOOLS:
            return refusal(
                Code.APPROVAL_REQUIRED,
                "Only the user can approve an order. Nothing was ordered. Use preview_order",
            )
        self._notice_unknown_allergies(call)
        if self._conversation.unknown_allergies and _offers_food(call):
            return refusal(
                Code.ALLERGY_NOT_VERIFIABLE,
                "The user has an allergy that the menus do not record. No dish can be checked,"
                " so do not recommend, add or order any",
            )
        if self._count > MAX_TOOL_CALLS:
            return refusal(Code.TOO_MANY_CALLS, "Stop using tools, and answer the user now")
        if not self._lookups.may_use(call.name):
            self.must_answer = True
            return refusal(Code.TOO_MANY_CALLS, ENOUGH)
        if _key(call) in self._changes_done | self._reads_done:
            if call.name in FILTERED_TOOLS:
                self._lookups.count_fruitless()
            return refusal(
                Code.REPEATED_CALL, "You already did exactly this. Use the earlier result"
            )
        if call.name in FILTERED_TOOLS and self._lookups.is_pointless(
            call.name, self.complete_arguments(call)
        ):
            self._lookups.count_fruitless()
            return refusal(Code.REPEATED_CALL, KNOWN)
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

    def _notice_unknown_allergies(self, call: ToolCall) -> None:
        """Remember an allergy that only the model has understood, before it can drop it."""
        if call.name not in FILTERED_TOOLS:
            return
        given = call.arguments.get("allergens")
        for name in given if isinstance(given, list) else [given]:
            if isinstance(name, str):
                self._conversation.unknown_allergies |= read_allergens(name)[1]

    def complete_arguments(self, call: ToolCall) -> dict[str, Any]:
        """Add the limits from earlier in the conversation, if the model left them out."""
        arguments = dict(call.arguments)
        if call.name not in FILTERED_TOOLS:
            return arguments
        conversation = self._conversation
        given = arguments.get("allergens") or []
        if conversation.allergens and isinstance(given, list):
            arguments["allergens"] = [*given, *sorted(conversation.allergens - {*given})]
        if conversation.diet and not arguments.get("diet"):
            arguments["diet"] = conversation.diet
        prices = [conversation.max_total, conversation.max_price, arguments.get("max_price")]
        try:
            prices = [Decimal(str(price)) for price in prices if price is not None]
        except InvalidOperation:
            return arguments  # The MCP server will refuse it.
        if prices:
            arguments["max_price"] = str(min(prices))
        return arguments

    def record(
        self, call: ToolCall, arguments: dict[str, Any], result: ToolResult
    ) -> ToolResult:
        """Remember what a call that ran has shown or changed. Return what the model gets."""
        if result.data is None:
            return result
        if call.name in self._changing:
            self._changes_done.add(_key(call))
            self._reads_done.clear()  # They may give another answer now.
        else:
            self._reads_done.add(_key(call))
        if call.name in FILTERED_TOOLS:
            self._remember_restrictions(arguments, result.data)
            self._conversation.budget = result.data.get("budget")
        if call.name == "get_menu":
            self._conversation.seen_dishes |= {dish["id"] for dish in result.data["dishes"]}
        if call.name in FILTERED_TOOLS and self._lookups.record(
            call.name, arguments, result.data
        ):
            return _with_note(result, note=NOTHING)
        limit = self._conversation.max_total
        if call.name in ("add_to_cart", "view_cart") and limit is not None:
            if Decimal(result.data["total"]) > limit:
                note = f"Above the user's limit of {limit} rupees. Tell them. It cannot be ordered"
                return _with_note(result, warning=note)
        return result

    def _remember_restrictions(self, arguments: dict[str, Any], data: dict[str, Any]) -> None:
        conversation = self._conversation
        before = (set(conversation.allergens), conversation.diet)
        if arguments.get("allergens"):
            # From the result, where "peanuts" has become "peanut".
            conversation.allergens |= set(data["restrictions"]["allergens"])
        conversation.diet = arguments.get("diet") or conversation.diet
        if before != (conversation.allergens, conversation.diet):
            conversation.seen_dishes.clear()  # They were shown under weaker restrictions.


def _with_note(result: ToolResult, **note: str) -> ToolResult:
    return replace(result, text=to_json({**note, **json.loads(result.text)}))


def _offers_food(call: ToolCall) -> bool:
    if call.name == "add_to_cart":
        return call.arguments.get("action") != "remove"
    return call.name in FILTERED_TOOLS | {"preview_order"}


async def find_conflict(
    conversation: Conversation, preview: dict[str, Any], tools: McpTools
) -> ToolResult | None:
    """Return a refusal if the previewed order breaks a limit from this conversation.

    The MCP server has already checked the limits in the profile.
    """
    total, limit = Decimal(preview["total"]), conversation.max_total
    if limit is not None and total > limit:
        return refusal(
            Code.OVER_BUDGET,
            f"The total of {total} rupees is above the limit of {limit} rupees from this"
            " conversation. Change the cart or the limit",
        )
    limit = conversation.max_price
    if limit is not None:
        if names := [i["name"] for i in preview["items"] if Decimal(i["unit_price"]) > limit]:
            return refusal(
                Code.OVER_BUDGET,
                f"Above the limit of {limit} rupees for one dish: {', '.join(names)}",
            )
    if not conversation.allergens and conversation.diet is None:
        return None

    # The cart can hold dishes from before the user mentioned an allergy. Whatever the menu
    # leaves out under today's restrictions must not be ordered.
    arguments = {
        "restaurant_id": preview["restaurant"]["id"],
        "allergens": sorted(conversation.allergens),
        "diet": conversation.diet,
        "limit": MENU_PAGE,
    }
    allowed: set[str] = set()
    offset, count = 0, 1
    while offset < count:
        menu = await tools.call("get_menu", {**arguments, "offset": offset})
        if menu.data is None:
            return menu  # Not checked, so not allowed.
        allowed |= {dish["id"] for dish in menu.data["dishes"]}
        offset, count = offset + MENU_PAGE, menu.data["total"]
    if names := [item["name"] for item in preview["items"] if item["dish_id"] not in allowed]:
        return refusal(
            Code.DISH_NOT_ALLOWED,
            "These dishes conflict with an allergy or diet from this conversation:"
            f" {', '.join(names)}. Remove or replace them",
        )
    return None


def _key(call: ToolCall) -> str:
    return json.dumps([call.name, call.arguments], sort_keys=True)
