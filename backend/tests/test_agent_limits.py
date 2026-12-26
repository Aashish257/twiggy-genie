"""Limits in the user's own words, and claims that no tool supports. All offline."""

from decimal import Decimal

import pytest

from app.agent.grounding import unsupported_claims
from app.agent.limits import read_limits
from app.llm.types import Message, Role


@pytest.mark.parametrize(
    ("text", "total", "price"),
    [
        ("something spicy under 300 that arrives in 30 minutes", 300, None),
        ("a dessert under 150.", 150, None),
        ("below ₹1,500", 1500, None),
        ("at most Rs. 299.50 please", Decimal("299.50"), None),
        ("my budget is now 2k", 2000, None),
        ("under 300, no, under 400", 400, None),
        ("max 150 each", None, 150),
        ("at most 250 rupees per dish, 900 budget, max 800", 800, 250),
        ("within 20 min", None, None),
        ("under 30 minutes", None, None),
        ("not more than 2 dishes", None, None),
        ("under 0", None, None),
        ("two dosas for 300", None, None),
        ("under 99999999999999", None, None),
    ],
)
def test_spending_limits(text: str, total, price) -> None:
    limits = read_limits(text)

    assert (limits.max_total, limits.max_price) == (total, price)


def test_only_clear_words_remove_the_limits() -> None:
    assert read_limits("Forget the budget").removes_limits
    assert read_limits("no limit").removes_limits
    assert not read_limits("It can be a bit more expensive").removes_limits
    assert not read_limits("no more than 400").removes_limits


@pytest.mark.parametrize(
    ("text", "allergens"),
    [
        ("chinese food, I am allergic to soy", {"soy"}),
        ("I'm allergic to peanuts, prawns and milk please", {"peanut", "shellfish", "dairy"}),
        ("allergic to fish and peanuts", {"peanut"}),
        ("I have a nut allergy", {"peanut", "tree_nut"}),
        ("jain food, gluten free", {"gluten"}),
        ("a vegetarian dinner without dairy or eggs", {"dairy", "egg"}),
        ("I can’t eat wheat", {"gluten"}),
        ("no peanuts", {"peanut"}),
        ("I'm not allergic to peanuts", set()),
        ("no paneer today", set()),
        ("egg fried rice please", set()),
        ("prawn curry", set()),
    ],
)
def test_allergies(text: str, allergens: set[str]) -> None:
    assert read_limits(text).allergens == allergens


def test_an_allergy_that_the_catalog_does_not_record_is_noticed() -> None:
    assert read_limits("I am allergic to sesame").has_unknown_allergy
    assert not read_limits("I am allergic to soy").has_unknown_allergy
    assert not read_limits("I am hungry").has_unknown_allergy


HISTORY = [
    Message(Role.USER, "Rice under 300, in 40 minutes"),
    Message(Role.TOOL, '{"dishes":[{"name":"Rice","price":"272.00","eta_minutes":44}]}'),
]


@pytest.mark.parametrize(
    "reply",
    [
        "Rice costs ₹272.",
        "Rice costs 272.00 rupees and takes 44 minutes.",
        "That is under your limit of Rs. 300.",
        "Would you like rice?",
        "I added 2 portions.",
        "No order has been placed.",
        "I have not placed an order.",
    ],
)
def test_supported_answers(reply: str) -> None:
    assert unsupported_claims(reply, HISTORY, order_was_read=False) == []


@pytest.mark.parametrize(
    ("reply", "claims"),
    [
        ("Rice costs ₹199.", ["₹199"]),
        ("It costs 1,272 rupees.", ["1,272 rupees"]),
        ("It arrives in 15 minutes.", ["15 minutes"]),
        ("I’ve placed your order!", ["I've placed"]),
        ("Your order has been cancelled.", ["order has been cancelled"]),
    ],
)
def test_invented_answers(reply: str, claims: list[str]) -> None:
    assert unsupported_claims(reply, HISTORY, order_was_read=False) == claims


def test_an_order_status_is_fine_after_reading_the_order() -> None:
    reply = "Your order was placed and is on its way."

    assert unsupported_claims(reply, HISTORY, order_was_read=True) == []
    assert unsupported_claims(reply, HISTORY, order_was_read=False)
