"""The texts for orders and cancellations. They are built from tool results, not by a model."""

from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from app.agent.approval import Action, Pending

UNCLEAR = 'I need a clear answer, because this is final. Reply only "yes" or "no".'
UNKNOWN = {
    Action.ORDER: (
        "The connection broke, so I do not know whether your order was placed. Reply"
        ' "yes" to check. This never orders twice.'
    ),
    Action.CANCELLATION: (
        "The connection broke, so I do not know whether your order was cancelled. Reply"
        ' "yes" to check.'
    ),
}
DECLINED = {
    Action.ORDER: "OK, I did not order anything. Your cart is unchanged.",
    Action.CANCELLATION: "OK, I did not cancel your order.",
}
DECLINED_UNKNOWN = "OK, I stopped. The earlier attempt may have worked, so ask me to track it."


def cannot_check(unknown: Iterable[str], allergens: Iterable[str]) -> str:
    """Explain why no food is offered. Code says it, so that it is never left out."""
    names = ", ".join(sorted(unknown))
    text = (
        f"I cannot check for this allergy: {names}. The menus do not record it, so I will not"
        " recommend, add or order food in this conversation."
    )
    if allergens := sorted(allergens):
        text += f" I also keep your other restriction: no {', '.join(allergens)}."
    return (
        f"{text}\nI can still show your cart, remove dishes, and track or cancel an order."
        " Please ask the restaurant directly. If I misread you, start a new conversation."
    )


def ask(pending: Pending, *, with_address: bool = True) -> str:
    """Show what the user is about to approve. The model gets it without the address."""
    details = pending.details
    if pending.action is Action.CANCELLATION:
        return "\n".join(
            [
                "Do you want to cancel this order? This cannot be undone.",
                "",
                *_lines(details),
                f"Status: {_words(details['status'])}",
                "",
                'Reply "yes" to cancel the order, or "no" to keep it.',
            ]
        )
    step, steps = details["step"], details["total_steps"]
    title = "Please check your order. Nothing has been ordered yet."
    question = 'Reply "yes" to order, or "no" to stop.'
    if steps > 1:
        title += f"\nIt is above ₹2,000, so I ask {steps} times. This is question {step}."
        if step < steps:
            question = 'Reply "yes" to continue, or "no" to stop.'
    lines = _lines(details)
    if with_address:
        lines.append(f"Deliver to: {_plain(details['delivery']['address'])}")
    lines.append(f"Estimated delivery: {details['eta_minutes']} minutes")
    return "\n".join([title, "", *lines, "", question])


def outcome(tool: str, data: dict[str, Any]) -> str | None:
    """What a tool found, in a few words, for the list of steps that the user sees."""
    if tool == "search_restaurants":
        return _count(data["total"], "restaurant")
    if tool == "get_menu":
        return f"{_plain(data['restaurant']['name'])}, {_count(data['total'], 'dish', 'dishes')}"
    if tool in ("add_to_cart", "view_cart", "preview_order"):
        return f"Total {rupees(data['total'])}"
    if tool in ("track_order", "cancel_order"):
        return _words(data["status"]).capitalize()
    return None


def ordered(order: dict[str, Any]) -> str:
    return "\n".join(
        [
            "Your order is placed.",
            "",
            *_lines(order),
            f"Estimated delivery: {order['eta_minutes']} minutes",
        ]
    )


def cancelled(order: dict[str, Any]) -> str:
    return "\n".join(["Your order is cancelled.", "", *_lines(order)])


def _lines(details: dict[str, Any]) -> list[str]:
    return [
        _plain(details["restaurant"]["name"]),
        *(
            f"- {item['quantity']} x {_plain(item['name'])}, {rupees(item['unit_price'])} each:"
            f" {rupees(item['line_total'])}"
            for item in details["items"]
        ),
        f"Total: {rupees(details['total'])}",
    ]


def rupees(amount: str | Decimal) -> str:
    return f"₹{Decimal(amount):,.2f}"


def _plain(text: str) -> str:
    """Keep a name on one line, so that it cannot look like a part of the summary."""
    return " ".join(text.split())


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _words(status: str) -> str:
    return status.replace("_", " ")
