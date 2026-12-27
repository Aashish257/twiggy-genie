"""Delivery time, spice level and quantity in the user's own words. All offline."""

import time

import pytest

from app.agent.wishes import Topic, read_wishes


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("what can be here in 25 minutes or less?", 25),
        ("order something under 300 that arrives in 30 minutes", 30),
        ("dinner within half an hour", 30),
        ("in an hour please", 60),
        ("30 min max", 30),
        ("20-30 minutes is fine", 30),
        ("in 20 to 35 mins", 35),
        ("a 40-minute delivery", 40),
        ("no more than 45 minutes", 45),
        ("within 20 minutes, no, within 30 minutes", 30),
        ("25 minute mein kuch bhejo", 25),
        ("under 300 rupees", None),
        ("for two", None),
        ("I waited 30 minutes", None),
        ("will my order arrive in 10 minutes?", None),
        ("something quick", None),
    ],
)
def test_delivery_time(text: str, minutes: int | None) -> None:
    wishes = read_wishes(text)
    assert (wishes.max_eta_minutes, wishes.unclear) == (minutes, None)


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("something spicy under 300", 4, None),
        ("a mild dinner", None, 2),
        ("nothing spicy please", None, 2),
        ("I don't like spicy food", None, 2),
        ("not spicy", None, 2),
        ("less spicy", None, 2),
        ("spice level 2 at most", None, 2),
        ("spice level 4 or more", 4, None),
        ("really hot, spice level at least 4", 4, None),
        ("max spice 3", None, 3),
        ("spice level 2-3", 2, 3),
        ("spice level 3", 3, 3),
        ("spice level below 3", None, 2),
        ("a mild snack, spice level 1 at most", None, 1),  # The number is more exact.
        ("kuch teekha chahiye", 4, None),
        ("teekha nahi", None, 2),
        ("Is the dal spicy?", None, None),
        ("How spicy is it?", None, None),
        ("order from Spice House 7", None, None),
        ("Spice Kitchen 16 please", None, None),
        ("I have a mild peanut allergy", None, None),
        ("Chilli Paneer", None, None),
    ],
)
def test_spice(text: str, low: int | None, high: int | None) -> None:
    wishes = read_wishes(text)
    assert (wishes.min_spice, wishes.max_spice, wishes.unclear) == (low, high, None)


@pytest.mark.parametrize(
    ("text", "quantity"),
    [
        ("order 10 paneer biryanis for the office", 10),
        ("order three plates of butter chicken", 3),
        ("chicken biryani for two", 2),
        ("dinner for 4 people", 4),
        ("2 naan", 2),
        ("make it two", 2),
        ("just one", 1),
        ("I want a dozen samosas", 12),
        ("order 25 masala dosas", 25),
        ("order something under 300", None),
        ("two dosas for 300", 2),
        ("show me 5 options", None),
        ("get me 3 options", None),
        ("arrives in 30 minutes", None),
        ("order from Spice House 7, whatever they recommend", None),
        ("add the one that is spicy", None),
        ("order 3 naan and 2 dal", None),
        ("order 3 butter chicken and a naan", None),
        ("add 2 more", None),
        ("remove 2 naan", None),
        ("Please add Chicken 65 from Dosa Co 87 to my cart.", None),
        ("spice level 4 or more", None),
        ("I want 4 star restaurants", None),
        ("dinner for 8 pm", None),
    ],
)
def test_quantity(text: str, quantity: int | None) -> None:
    assert read_wishes(text).quantity == quantity


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("something not too spicy", Topic.SPICE),
        ("a little spicy", Topic.SPICE),
        ("medium spicy", Topic.SPICE),
        ("mild but spicy", Topic.SPICE),
        ("spice level 9", Topic.SPICE),
        ("something hot", Topic.SPICE),
        ("must be here within 25", Topic.TIME),
        ("deliver by 8 pm", Topic.TIME),
        ("in about 30 minutes", Topic.TIME),
        ("a few plates of rice", Topic.QUANTITY),
    ],
)
def test_what_can_mean_several_things_is_asked(text: str, topic: Topic) -> None:
    wishes = read_wishes(text)
    assert wishes.unclear is topic
    assert (wishes.max_eta_minutes, wishes.min_spice, wishes.max_spice) == (None, None, None)


def test_a_number_alone_answers_the_question() -> None:
    assert read_wishes("30", Topic.TIME).max_eta_minutes == 30
    assert read_wishes("3 please", Topic.SPICE).max_spice == 3
    assert read_wishes("3 please", Topic.SPICE).quantity is None
    assert read_wishes("4", Topic.QUANTITY).quantity == 4
    assert read_wishes("9", Topic.SPICE).unclear is Topic.SPICE
    assert read_wishes("30").max_eta_minutes is None


def test_only_clear_words_remove_a_limit() -> None:
    for text in ("forget the time limit", "no time limit", "time doesn't matter", "no hurry"):
        assert read_wishes(text).forgets_time, text
    for text in ("any spice level", "spice doesn't matter", "I don't mind spicy"):
        assert read_wishes(text).forgets_spice, text
    for text in ("ok", "that one then", "no spice", "no time to cook", "sounds good"):
        wishes = read_wishes(text)
        assert not (wishes.forgets_spice or wishes.forgets_time), text


@pytest.mark.parametrize("text", ["spice " * 180, "10 " * 330, "not " * 250, "for two and " * 80])
def test_long_messages_are_read_quickly(text: str) -> None:
    started = time.perf_counter()
    read_wishes(text)
    assert time.perf_counter() - started < 0.2
