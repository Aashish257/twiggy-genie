"""Rules that hold whatever the model decides. The model only suggests tool calls."""

import json
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

from app.agent.conversation import Conversation
from app.agent.limits import read_allergens
from app.agent.lookups import ENOUGH, KNOWN, NOTHING, Lookups
from app.agent.summaries import explain_nothing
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
        # Why searches of this turn found nothing, as the search has checked it.
        self.reasons: set[str] = set()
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

    def with_quantity(self, call: ToolCall) -> ToolCall:
        """Use the quantity that the user asked for, whatever the model has made of it."""
        is_add = call.name == "add_to_cart" and call.arguments.get("action", "add") == "add"
        if not (is_add and self._conversation.is_quantity_open):
            return call
        return replace(
            call, arguments={**call.arguments, "quantity": self._conversation.quantity}
        )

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
        self._add_wishes(arguments)
        prices = [conversation.max_total, conversation.max_price, arguments.get("max_price")]
        try:
            prices = [Decimal(str(price)) for price in prices if price is not None]
        except InvalidOperation:
            return arguments  # The MCP server will refuse it.
        if prices:
            arguments["max_price"] = str(min(prices))
        return arguments

    def _add_wishes(self, arguments: dict[str, Any]) -> None:
        """The model can ask for less time or a smaller range, but not for more."""
        wanted = self._conversation
        if wanted.max_eta_minutes is not None:
            given = arguments.get("max_eta_minutes")
            arguments["max_eta_minutes"] = _stricter(min, given, wanted.max_eta_minutes)
        if (wanted.min_spice, wanted.max_spice) == (None, None):
            return
        low = _stricter(max, arguments.get("min_spice"), wanted.min_spice)
        high = _stricter(min, arguments.get("max_spice"), wanted.max_spice)
        if isinstance(low, int) and isinstance(high, int) and low > high:
            low, high = wanted.min_spice, wanted.max_spice  # The model contradicts the user.
        for name, value in (("min_spice", low), ("max_spice", high)):
            arguments.pop(name, None)
            if value is not None:
                arguments[name] = value

    def record(
        self, call: ToolCall, arguments: dict[str, Any], result: ToolResult
    ) -> ToolResult:
        """Remember what a call that ran has shown or changed. Return what the model gets."""
        if result.data is None:
            return result
        if call.name in self._changing:
            self._changes_done.add(_key(call))
            self._reads_done.clear()  # They may give another answer now.
            if call.arguments.get("action", "add") in ("add", "set"):
                self._conversation.is_quantity_open = False
                self._conversation.has_added = True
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
            reasons = result.data.get("nothing_because")
            if not reasons:
                return _with_note(result, note=NOTHING)
            self.reasons |= set(reasons)
            return _with_note(result, verified_reason=explain_nothing(reasons), note=NOTHING)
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


def _stricter(choose: Any, given: Any, wanted: int | None) -> Any:
    if given is None or wanted is None:
        return wanted if given is None else given
    # Anything else than a number is left for the MCP server to refuse.
    return choose(given, wanted) if isinstance(given, int) else given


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
    needs_menu = conversation.allergens or conversation.diet or _has_wishes(conversation)
    if not needs_menu:
        return None

    # The cart can hold dishes from before the user mentioned an allergy or a limit. Whatever
    # the menu leaves out under today's restrictions must not be ordered.
    arguments = {
        "restaurant_id": preview["restaurant"]["id"],
        "allergens": sorted(conversation.allergens),
        "diet": conversation.diet,
        "limit": MENU_PAGE,
    }
    allowed: dict[str, dict[str, Any]] = {}
    offset, count = 0, 1
    while offset < count:
        menu = await tools.call("get_menu", {**arguments, "offset": offset})
        if menu.data is None:
            return menu  # Not checked, so not allowed.
        allowed |= {dish["id"]: dish for dish in menu.data["dishes"]}
        offset, count = offset + MENU_PAGE, menu.data["total"]
    if names := [item["name"] for item in preview["items"] if item["dish_id"] not in allowed]:
        return refusal(
            Code.DISH_NOT_ALLOWED,
            "These dishes conflict with an allergy or diet from this conversation:"
            f" {', '.join(names)}. Remove or replace them",
        )
    broken = [
        problem
        for item in preview["items"]
        for problem in _broken_wishes(allowed[item["dish_id"]], conversation)
    ]
    if broken:
        return refusal(
            Code.LIMIT_NOT_MET,
            f"{'. '.join(broken)}. Replace the dish, or tell me clearly to change the limit",
        )
    return None


def _has_wishes(conversation: Conversation) -> bool:
    limits = (conversation.max_eta_minutes, conversation.min_spice, conversation.max_spice)
    return limits != (None, None, None)


def _broken_wishes(dish: dict[str, Any], conversation: Conversation) -> list[str]:
    """Compare a dish from the menu with the delivery time and spice that the user set."""
    problems = []
    name, minutes, spice = dish["name"], dish["eta_minutes"], dish["spice_level"]
    longest = conversation.max_eta_minutes
    if longest is not None and minutes is None:
        problems.append(f"The delivery time of {name} is not known, and your limit is {longest}")
    elif longest is not None and minutes > longest:
        problems.append(f"{name} takes {minutes} minutes, and your limit is {longest}")
    low, high = conversation.min_spice, conversation.max_spice
    if low is not None and spice < low:
        problems.append(f"{name} has spice level {spice}, and you asked for at least {low}")
    if high is not None and spice > high:
        problems.append(f"{name} has spice level {spice}, and you asked for at most {high}")
    return problems


def _key(call: ToolCall) -> str:
    return json.dumps([call.name, call.arguments], sort_keys=True)
