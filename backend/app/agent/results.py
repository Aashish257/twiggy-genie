"""What the tools returned in one turn, for showing it to the user next to the answer.

Everything here comes from tool results. The text of the model only decides which dishes come
first, and never adds a dish, a price or a quantity.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.agent import summaries
from app.agent.conversation import Conversation
from app.agent.guard import FILTERED_TOOLS
from app.agent.tools import ToolResult
from app.api.routes.cart import ItemResponse
from app.api.routes.restaurants import DishResult, RestrictionsResponse
from app.refusals import Code

MAX_DISHES = 24
# The user can act on these. The others are only between Genie and its tools.
EXPLAINED = frozenset(
    {
        Code.OVER_BUDGET,
        Code.DISH_NOT_ALLOWED,
        Code.LIMIT_NOT_MET,
        Code.DIFFERENT_RESTAURANT,
        Code.RESTAURANT_CLOSED,
        Code.QUANTITY_LIMIT,
        Code.NOT_DELIVERABLE,
    }
)
_ID = re.compile(r"\b[DR]\d{3,}\b")


@dataclass(frozen=True)
class FinishedCall:
    name: str
    arguments: dict[str, Any]
    result: ToolResult


class FoundDish(DishResult):
    restaurant: str
    is_named: bool  # The answer names it.


class CartChange(BaseModel):
    action: str  # add, set, remove or clear.
    name: str | None  # Unknown for a removed dish that no tool has shown.
    quantity: int | None  # How many were added, or the new quantity after "set".


class CartAfter(BaseModel):
    """The cart as it was after this answer."""

    version: int
    restaurant: str | None
    items: list[ItemResponse]
    total: Decimal
    has_problems: bool
    # A limit from the conversation that this cart breaks, so that it cannot be ordered.
    broken_limit: Decimal | None
    changes: list[CartChange]


class PlacedOrder(BaseModel):
    """An order that the server has saved. The address is only on the page of the orders."""

    id: str
    restaurant: str
    items: list[ItemResponse]
    total: Decimal
    eta_minutes: int


class Refusal(BaseModel):
    tool: str | None  # None if Genie refused before using any tool.
    code: Code
    detail: str | None


class Results(BaseModel):
    dishes: list[FoundDish]
    total_dishes: int  # Can be more than there are in the list.
    found_nothing: bool
    restrictions: RestrictionsResponse | None  # What the last search left out.
    cart: CartAfter | None
    order: PlacedOrder | None
    refusals: list[Refusal]


def collect(calls: Sequence[FinishedCall], conversation: Conversation, answer: str) -> Results:
    reads = [
        call.result.data
        for call in calls
        if call.name in FILTERED_TOOLS and call.result.data is not None
    ]
    dishes, total = _dishes(reads, conversation, answer)
    return Results(
        dishes=dishes,
        total_dishes=total,
        found_nothing=bool(reads) and all(read["total"] == 0 for read in reads),
        restrictions=reads[-1]["restrictions"] if reads else None,
        cart=_cart(calls, conversation),
        order=_order(calls),
        refusals=_refusals(calls, conversation, answer),
    )


def _dishes(
    reads: list[dict[str, Any]], conversation: Conversation, answer: str
) -> tuple[list[FoundDish], int]:
    if conversation.unknown_allergies:
        return [], 0  # No dish can be checked, also not one from before that became clear.
    found: dict[str, dict[str, Any]] = {}
    totals: dict[str, int] = {}
    for read in reads:
        for dish in read.get("dishes", []):
            # Dishes from before the restrictions became stricter are no longer in there.
            if dish["id"] in conversation.seen_dishes:
                restaurant = read["restaurant"]
                found[dish["id"]] = dish | {"restaurant": restaurant["name"]}
                totals[restaurant["id"]] = read["total"]
    named = _named({dish["name"] for dish in found.values()}, answer)
    dishes = [FoundDish(**dish, is_named=dish["name"] in named) for dish in found.values()]
    dishes.sort(key=lambda dish: not dish.is_named)
    return dishes[:MAX_DISHES], max(sum(totals.values()), len(dishes))


def _named(names: set[str], answer: str) -> set[str]:
    """Return the names in the answer. "Dosa (Large)" does not also name "Dosa"."""
    text = " ".join(answer.split()).casefold()
    found = set()
    for name in sorted(names, key=len, reverse=True):
        pattern = rf"(?<!\w){re.escape(' '.join(name.split()).casefold())}(?!\w)"
        text, count = re.subn(pattern, "\n", text)
        if count:
            found.add(name)
    return found


def _cart(calls: Sequence[FinishedCall], conversation: Conversation) -> CartAfter | None:
    names: dict[str, str] = {}
    changes = []
    cart = None
    for call in calls:
        data = call.result.data
        if data is None:
            continue
        for dish in data.get("dishes", []):
            names[dish["id"]] = dish["name"]
        if call.name not in ("add_to_cart", "view_cart"):
            continue
        cart = data
        names |= {item["dish_id"]: item["name"] for item in data["items"]}
        if call.name == "add_to_cart":
            action = call.arguments.get("action") or "add"
            quantity = call.arguments.get("quantity")
            changes.append(
                CartChange(
                    action=action,
                    name=names.get(call.arguments.get("dish_id") or ""),
                    quantity=(quantity or 1) if action == "add" else quantity,
                )
            )
    if cart is None:
        return None
    limit = conversation.max_total
    return CartAfter(
        version=cart["version"],
        restaurant=cart["restaurant"]["name"] if cart["restaurant"] else None,
        items=cart["items"],
        total=cart["total"],
        has_problems=bool(cart["problems"]),
        broken_limit=limit if limit is not None and Decimal(cart["total"]) > limit else None,
        changes=changes,
    )


def _order(calls: Sequence[FinishedCall]) -> PlacedOrder | None:
    for call in calls:
        data = call.result.data
        # Above ₹2,000, the first approval returns another confirmation instead of an order.
        if call.name == "place_order" and data is not None and data["result"] == "placed":
            order = data["order"]
            return PlacedOrder(**order | {"restaurant": order["restaurant"]["name"]})
    return None


def _refusals(
    calls: Sequence[FinishedCall], conversation: Conversation, answer: str
) -> list[Refusal]:
    refusals = []
    if conversation.unknown_allergies:
        explanation = summaries.cannot_check(
            conversation.unknown_allergies, conversation.allergens
        )
        if answer.startswith(explanation):
            code = Code.ALLERGY_NOT_VERIFIABLE
            refusals.append(Refusal(tool=None, code=code, detail=None))
    for call in calls:
        if call.result.code not in EXPLAINED:
            continue
        message = json.loads(call.result.text)["message"]
        # Users do not know the IDs, so a message with one is not for them.
        detail = None if _ID.search(message) else message
        refusal = Refusal(tool=call.name, code=call.result.code, detail=detail)
        if refusal not in refusals:
            refusals.append(refusal)
    return refusals
