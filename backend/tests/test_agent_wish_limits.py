"""The delivery time, spice level and quantity hold from the first search to the order.

Only the language model is simulated, and it always tries to break them. In the test catalog
Plain Rice takes 10 minutes (spice 0), Chilli Paneer 20 (4), and Chicken Noodles 25.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.agent.conversation import Conversation
from app.agent.grounding import invented_reasons, is_meaningless
from app.db.models import Dish
from app.llm.mock import MockProvider
from app.llm.types import Failure, ProviderError
from tests.support import change_catalog
from tests.test_agent_conversation import ASHA, Turn
from tests.test_chat import MENU, Chat, add, codes, results, says, uses

PREVIEW = uses("preview_order")
SEARCH = "search_restaurants"


def sent(message: str, *earlier: str, **arguments) -> dict:
    """The filters that reach the search after these messages."""
    conversation = Conversation(ASHA)
    for text in (*earlier, message):
        conversation.remember_limits(text)
    return Turn(conversation).call(SEARCH, **arguments)


def test_the_model_can_only_make_the_limits_stricter() -> None:
    wish = "something mild within 25 minutes"

    assert sent(wish) == {"max_eta_minutes": 25, "max_spice": 2}
    assert sent(wish, max_eta_minutes=60, max_spice=5) == {"max_eta_minutes": 25, "max_spice": 2}
    assert sent(wish, max_eta_minutes=15, max_spice=1) == {"max_eta_minutes": 15, "max_spice": 1}
    # It asks for the opposite of what the user wants.
    assert sent(wish, min_spice=4)["max_spice"] == 2
    assert "min_spice" not in sent(wish, min_spice=4)
    assert sent("spicy please", max_spice=2) == {"min_spice": 4}
    # Wrong values must reach the MCP server, which refuses them.
    assert sent(wish, max_eta_minutes="soon")["max_eta_minutes"] == "soon"


def test_the_limits_survive_other_messages_until_the_user_changes_them() -> None:
    first = "something mild within 25 minutes"

    for later in ("what about rice?", "no, paneer instead", "yes", "add it", "something else"):
        assert sent(later, first) == {"max_eta_minutes": 25, "max_spice": 2}, later
    assert sent("40 minutes is fine", first) == {"max_eta_minutes": 40, "max_spice": 2}
    assert sent("make it spicy", first) == {"max_eta_minutes": 25, "min_spice": 4}
    assert sent("time doesn't matter", first) == {"max_spice": 2}
    assert sent("any spice level", first) == {"max_eta_minutes": 25}


def test_a_new_limit_makes_earlier_menus_invalid() -> None:
    conversation = Conversation(ASHA)
    Turn(conversation).menu("D1")

    conversation.remember_limits("within 20 minutes")

    assert Turn(conversation).call("add_to_cart", dish_id="D1") == "dish_not_seen"


@pytest.fixture
def chat(api: TestClient, saved_catalog):
    def start(*answers, **profile) -> tuple[Chat, MockProvider]:
        model = MockProvider(*answers)
        return Chat(api, model, **profile), model

    return start


def set_minutes(api: TestClient, dish_id: str, minutes: int) -> None:
    """The restaurant is where the user is, so there is no travel time."""
    change_catalog(api, update(Dish).where(Dish.id == dish_id).values(prep_minutes=minutes))


@pytest.mark.integration
@pytest.mark.parametrize(("minutes", "is_allowed"), [(25, True), (26, False)])
def test_within_25_minutes_does_not_allow_26(api, chat, minutes: int, is_allowed: bool) -> None:
    set_minutes(api, "D9004", minutes)
    user, model = chat(MENU, add("D9004"), PREVIEW, says("Sorry, that takes too long."))

    answer = user.say("Noodles within 25 minutes please")

    menu = results(model.requests[1])[0]
    assert ("D9004" in [dish["id"] for dish in menu["dishes"]]) is is_allowed
    assert (answer["awaiting"] == "order") is is_allowed
    assert (user.quantities() == {"D9004": 1}) is is_allowed
    if not is_allowed:
        assert codes(answer)[:2] == [None, "dish_not_seen"]
        assert all(dish["eta_minutes"] <= 25 for dish in answer["results"]["dishes"])


@pytest.mark.integration
@pytest.mark.parametrize(
    ("wish", "reason"),
    [
        ("Order it, but within 24 minutes", "takes 25 minutes, and your limit is 24"),
        ("Order it, but only if it is spicy", "you asked for at least 4"),
        ("Order it, spice level 1 at most", "you asked for at most 1"),
    ],
)
def test_a_cart_from_before_the_limit_is_not_offered(chat, wish: str, reason: str) -> None:
    user, model = chat(PREVIEW, says("That does not fit."))
    user.add("D9004")  # 25 minutes, spice level 2.

    answer = user.say(wish)

    assert (answer["awaiting"], codes(answer)) == (None, ["limit_not_met"])
    assert reason in results(model.requests[1])[0]["message"]
    assert reason in answer["results"]["refusals"][0]["detail"]
    # The button of the website uses no model, and must not be a way around it.
    review = user._api.post(
        "/api/chat/stream",
        json={
            "action": "review_order",
            "message_id": "00000000-0000-4000-8000-000000000001",
            "conversation_id": user.id,
        },
        headers=user._headers,
    )
    assert "cannot be ordered yet" in review.text and reason in review.text
    user.say("yes")
    assert user.orders() == []


@pytest.mark.integration
def test_the_limits_are_checked_again_before_the_order(api, chat) -> None:
    user, _ = chat(MENU, add("D9004"), PREVIEW)
    assert user.say("Noodles within 25 minutes")["awaiting"] == "order"
    set_minutes(api, "D9004", 26)

    answer = user.say("yes")

    assert codes(answer) == ["limit_not_met"]
    assert answer["reply"].startswith("Nothing was ordered. Chicken Noodles takes 26 minutes")
    assert (answer["awaiting"], user.orders()) == (None, [])
    user.say("yes")
    assert user.orders() == []


@pytest.mark.integration
def test_an_order_within_the_limits_is_placed(chat) -> None:
    user, _ = chat(MENU, add("D9002"), PREVIEW)
    user.say("Something spicy within 20 minutes")

    assert user.say("yes")["reply"].startswith("Your order is placed.")
    assert len(user.orders()) == 1


@pytest.mark.integration
def test_a_substitute_keeps_the_quantity_and_the_limits(chat) -> None:
    user, model = chat(
        uses(SEARCH, q="sushi"),
        says("There is no sushi here. Would you like something else?"),
        MENU,
        add("D9002", quantity=1),
        says("I added Chilli Paneer."),
        add("D9001"),
        uses("add_to_cart", action="remove", dish_id="D9002"),
        says("Here is rice."),
        add("D9002"),
        says("Added."),
    )

    user.say("Order 3 sushi within 20 minutes")
    answer = user.say("Add Chilli Paneer then")
    assert user.quantities() == {"D9002": 3}
    # The user sees what was really added, and not what the model asked for.
    assert answer["results"]["cart"]["changes"][0]["quantity"] == 3
    user.say("Rice instead")
    assert user.quantities() == {"D9001": 3}
    # One more dish is not a substitute, so it does not come three times.
    user.say("Also add Chilli Paneer")
    assert user.quantities() == {"D9001": 3, "D9002": 1}
    assert results(model.requests[3])[-1]["dishes"][0]["eta_minutes"] <= 20


@pytest.mark.integration
def test_an_ambiguous_limit_is_asked_without_a_model(chat) -> None:
    user, model = chat(MENU, says("Plain Rice is not spicy."))

    asked = user.say("Something not too spicy, within 25 minutes")
    assert "How spicy may it be?" in asked["reply"]
    assert (asked["status"], asked["model_calls"], asked["tools"]) == ("answered", 0, [])
    user.say("1")

    dishes = results(model.requests[1])[0]["dishes"]
    assert dishes and all(dish["spice_level"] <= 1 for dish in dishes)
    assert "at most 25 minutes" in model.requests[1].messages[0].content


@pytest.mark.integration
def test_other_rules_still_hold_with_these_limits(chat) -> None:
    user, _ = chat(MENU, add("D9004", quantity=9), PREVIEW, says("No."), allergens=["dairy"])
    first = user.say("9 noodles within 25 minutes")
    assert first["question"]["total_steps"] == 2  # ₹2,250.
    assert user.say("yes")["question"]["step"] == 2
    assert user.orders() == []

    user.use_models(MockProvider(PREVIEW, says("They have soy.")))
    assert codes(user.say("I am allergic to soy. Order it")) == ["dish_not_allowed"]
    assert user.orders() == []


@pytest.mark.integration
@pytest.mark.parametrize("bad", [".", "…", "null", ""])
def test_an_empty_answer_becomes_a_useful_one(chat, bad: str) -> None:
    user, model = chat(MENU, says(bad), says("Take the Plain Rice."))
    assert user.say("I am hungry")["reply"] == "Take the Plain Rice."
    assert "empty" in model.requests[2].messages[0].content

    user, _ = chat(MENU, says(bad), says(bad))
    answer = user.say("Something mild within 10 minutes")
    assert answer["status"] == "answered"
    assert answer["reply"] == (
        "Spice Corner has these dishes for you:\n"
        "- Plain Rice, ₹100.00, spice level 0, 10 minutes\n"
        "Which one would you like?"
    )

    user, _ = chat(uses(SEARCH, q="sushi"), says(bad), says(bad))
    assert "No open restaurant in this city offers it" in user.say("I want sushi")["reply"]

    user, _ = chat(MENU, add("D9001", quantity=3), says(bad), says(bad), says(bad), says(bad))
    assert "- 3 x Plain Rice, ₹100.00 each: ₹300.00" in user.say("3 rice please")["reply"]
    assert "What would you like" in user.say("Hello")["reply"]


@pytest.mark.integration
def test_an_invented_price_is_replaced_by_the_real_ones(chat) -> None:
    wrong = says("Plain Rice is ₹49.")
    user, _ = chat(MENU, wrong, wrong)

    reply = user.say("Something mild within 10 minutes")["reply"]

    assert "₹49" not in reply and "- Plain Rice, ₹100.00" in reply


@pytest.mark.integration
def test_a_fallback_says_what_was_refused(chat) -> None:
    user, _ = chat(PREVIEW, says("."), says("."))
    user.add("D9004")

    reply = user.say("Order it within 20 minutes")["reply"]

    assert reply.startswith("That was not possible. Chicken Noodles takes 25 minutes")


@pytest.mark.integration
def test_a_provider_that_fails_is_not_an_empty_answer(chat) -> None:
    user, _ = chat(ProviderError("mock", Failure.UNAVAILABLE, "HTTP 503"))

    assert user.say("Hello")["status"] == "model_unavailable"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("filters", "profile", "reasons"),
    [
        ({"q": "sushi"}, {}, ["not_offered"]),
        ({"q": "noodles"}, {"diet": "veg"}, ["diet"]),
        ({"q": "noodles"}, {"allergens": ["soy"]}, ["allergens"]),
        ({"q": "noodles", "max_eta_minutes": 24}, {}, ["delivery_time"]),
        ({"q": "noodles", "min_spice": 4}, {}, ["spice"]),
        ({"q": "noodles", "max_price": 249}, {}, ["price"]),
        # Neither alone would help.
        ({"q": "noodles", "max_price": 249, "min_spice": 4}, {}, ["price", "spice"]),
        ({"q": "noodles"}, {}, []),
        # The closed restaurant and the ones in other cities do not count.
        ({"q": "always shut"}, {}, ["not_offered"]),
    ],
)
def test_the_search_knows_why_it_found_nothing(chat, filters, profile, reasons) -> None:
    user, _ = chat(**profile)

    assert user.use(SEARCH, **filters)["nothing_because"] == reasons


@pytest.mark.integration
def test_an_invented_reason_is_corrected_or_replaced(chat) -> None:
    wrong = "Sushi is not available because of your vegetarian diet."
    user, model = chat(uses(SEARCH, q="sushi"), says(wrong), says("No restaurant has sushi."))
    assert user.say("I want sushi")["reply"] == "No restaurant has sushi."
    assert "whatever the limits are" in results(model.requests[1])[0]["verified_reason"]

    user, _ = chat(uses(SEARCH, q="sushi"), says(wrong), says(wrong))
    reply = user.say("I want sushi")["reply"]
    assert "diet" not in reply and "No open restaurant in this city offers it" in reply


@pytest.mark.parametrize(
    ("reply", "verified", "invented"),
    [
        ("It is not available for your vegetarian diet.", {"not_offered"}, ["diet"]),
        ("No soup fits your allergies.", {"price"}, ["allergens"]),
        ("There is none because of your soy allergy.", {"allergens"}, []),
        ("Nothing matches your diet and price limit.", {"price"}, ["diet"]),
        ("Not available due to your dietary restrictions.", {"allergens"}, []),
        ("There is no soup. For your vegetarian diet, I suggest dal.", {"not_offered"}, []),
        ("It is not available for your vegetarian diet.", set(), []),  # Nothing is known.
    ],
)
def test_invented_reasons(reply: str, verified: set, invented: list) -> None:
    assert invented_reasons(reply, verified) == invented


def test_meaningless_answers() -> None:
    assert all(is_meaningless(text) for text in ("", " . ", "...", "👍", "null", "-", "**"))
    assert not any(is_meaningless(text) for text in ("Done.", "हाँ", "OK, 2 naan", "No"))


def test_the_model_is_told_about_the_limits() -> None:
    conversation = Conversation(ASHA)
    conversation.remember_limits("mild, within 25 minutes")

    text = conversation.describe_limits()

    assert "at most 25 minutes" in text and "Spice level 2 or less" in text
