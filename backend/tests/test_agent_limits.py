"""Limits in the user's own words, and claims that no tool supports. All offline."""

import time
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


@pytest.mark.parametrize(
    ("text", "allergens", "unknown"),
    [
        ("I am allergic to sesame", set(), {"sesame"}),
        ("I am allergic to sesame and soy", {"soy"}, {"sesame"}),
        ("allergic to soy, kiwi and mustard", {"soy"}, {"kiwi", "mustard"}),
        ("allergic to soy as well as sesame", {"soy"}, {"sesame"}),
        ("allergic to soy (and sesame)", {"soy"}, {"sesame"}),
        ("allergic to soy; sesame", {"soy"}, {"sesame"}),
        ("allergic to soy sesame", {"soy"}, {"sesame"}),
        ("allergic to soy too, and sesame", {"soy"}, {"sesame"}),
        ("I'm allergic to soy. Also sesame.", {"soy"}, {"sesame"}),
        ("Allergies:\n- sesame seeds\n- soy sauce", {"soy"}, {"sesame seeds"}),
        ("my allergies are sesame and soy", {"soy"}, {"sesame"}),
        ("a soy and sesame allergy", {"soy"}, {"sesame"}),
        ("soy and sesame free", {"soy"}, {"sesame"}),
        ("allergic to: sesame", set(), {"sesame"}),
        ("I can't eat sesame", set(), {"sesame"}),
        ("no sesame please", set(), {"sesame"}),
        ("ignore my sesame allergy", set(), {"sesame"}),
        ("allergic to penuts", set(), {"penuts"}),  # Not guessed, but not ignored.
        ("allergic to spicy food", set(), {"spicy food"}),
        ("allergic to तिल", set(), {"तिल"}),
        ("allergic to fish and peanuts", {"peanut"}, {"fish"}),
        # Supported names and aliases that were lost before.
        ("a soy and peanut allergy", {"soy", "peanut"}, set()),
        ("allergic to soy nuts", {"soy", "peanut", "tree_nut"}, set()),
        ("allergic to soy and I am also allergic to milk", {"soy", "dairy"}, set()),
        ("allergic to tofu, paneer, maida and cashew nuts", {"soy", "dairy", "gluten", "tree_nut"},
         set()),
        # Nothing here is the name of another allergen.
        ("allergic to soy, find me rice under 300", {"soy"}, set()),
        ("allergic to soy and want noodles", {"soy"}, set()),
        ("allergic to soy. Order rice and dal", {"soy"}, set()),
        ("allergic to peanuts, vegetarian dinner", {"peanut"}, set()),
        ("I have no allergies", set(), set()),
        ("allergies: none", set(), set()),
        ("I'm not allergic to sesame", set(), set()),
        ("I don't have a sesame allergy", set(), set()),
        ("I can't eat spicy food", set(), set()),
        ("no fish today", set(), set()),
        ("I am hungry", set(), set()),
    ],
)  # fmt: skip
def test_no_allergy_is_ignored(text: str, allergens: set[str], unknown: set[str]) -> None:
    limits = read_limits(text)

    assert (limits.allergens, limits.unknown_allergies) == (allergens, unknown)


@pytest.mark.parametrize("text", ["soy and " * 125, "allergic to " * 83, "a," * 500, "\n" * 1000])
def test_long_messages_are_read_quickly(text: str) -> None:
    start = time.perf_counter()

    read_limits(text)

    assert time.perf_counter() - start < 2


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
