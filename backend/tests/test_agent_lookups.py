"""Genie must stop searching when nothing can be found, and must not stop too early."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.agent.conversation import Conversation
from app.agent.language import detect_language, is_other_language
from app.agent.lookups import Lookups
from app.agent.tools import ToolResult
from app.llm.mock import MockProvider
from app.llm.types import Message, ToolCall
from tests.test_agent_conversation import ASHA, Turn
from tests.test_chat import MENU, Chat, codes, results, says, uses

SEARCH = "search_restaurants"


def after_nothing(tool: str = SEARCH, **filters) -> Lookups:
    lookups = Lookups()
    lookups.record(tool, filters, {"total": 0, "restaurants": []})
    return lookups


@pytest.mark.parametrize(
    ("empty", "next_search"),
    [
        ({"q": "biryani"}, {"q": "Chicken BIRYANI"}),
        ({"q": "biryani"}, {"q": "biryani", "cuisine": "Biryani"}),
        ({"cuisine": "Desserts", "max_price": "150"}, {"cuisine": "Desserts", "max_price": 100}),
        ({"cuisine": "Desserts"}, {"cuisine": "Desserts", "q": "cake", "min_rating": 4}),
        ({"max_eta_minutes": 20}, {"max_eta_minutes": 15}),
        ({"min_spice": 4}, {"min_spice": 5, "sort": "price"}),
        ({"allergens": ["soy"]}, {"allergens": ["Soy", "egg"], "diet": "veg"}),
        ({"diet": "nonveg", "q": "sushi"}, {"q": "sushi"}),  # Nonveg filters nothing.
    ],
)
def test_a_search_that_cannot_find_anything_is_recognized(empty: dict, next_search: dict):
    assert after_nothing(**empty).is_pointless(SEARCH, next_search)


@pytest.mark.parametrize(
    ("empty", "next_search"),
    [
        ({"q": "chicken biryani"}, {"q": "biryani"}),
        ({"q": "biryani", "cuisine": "Biryani"}, {"q": "biryani"}),
        ({"cuisine": "Desserts"}, {"cuisine": "Healthy"}),
        ({"max_price": 150}, {"max_price": 200}),
        ({"max_price": 150}, {}),
        ({"min_spice": 4}, {"min_spice": 3}),
        ({"max_eta_minutes": 20}, {"max_eta_minutes": 30}),
        ({"allergens": ["soy"]}, {"allergens": ["egg"]}),
        ({"diet": "jain"}, {"diet": "veg"}),
        ({"q": "sushi"}, {"q": "sushi", "city": "Delhi"}),
        ({"max_price": 150}, {"max_price": "cheap"}),
    ],
)
def test_a_search_that_could_find_something_is_allowed(empty: dict, next_search: dict):
    assert not after_nothing(**empty).is_pointless(SEARCH, next_search)


def test_an_empty_menu_says_nothing_about_other_restaurants():
    lookups = after_nothing("get_menu", restaurant_id="R1", q="rice")

    assert lookups.is_pointless("get_menu", {"restaurant_id": "R1", "q": "fried rice"})
    assert not lookups.is_pointless("get_menu", {"restaurant_id": "R2", "q": "fried rice"})
    assert not lookups.is_pointless(SEARCH, {"q": "fried rice"})


def found(*ids: str) -> dict:
    return {
        "restrictions": {"diets": [], "allergens": []},
        "restaurants": [{"id": id} for id in ids],
        "total": len(ids),
    }


def test_searches_end_after_four_that_bring_nothing_new():
    turn = Turn(Conversation(ASHA))

    assert isinstance(turn.call(SEARCH, found("R1"), q="a"), dict)
    assert isinstance(turn.call(SEARCH, found("R1"), q="b"), dict)  # The same restaurant.
    assert isinstance(turn.call(SEARCH, found(), q="c"), dict)
    assert turn.call(SEARCH, found(), q="cc") == "repeated_call"  # Cannot match either.
    assert turn.call(SEARCH, found("R1"), q="a") == "repeated_call"
    assert not turn.guard.must_answer
    assert isinstance(turn.menu("D1"), dict)  # An alternative can still be found.
    assert turn.call(SEARCH, found("R2"), q="d") == "too_many_calls"
    assert turn.guard.must_answer
    # The next message starts again.
    assert isinstance(Turn(Conversation(ASHA)).call(SEARCH, found("R2"), q="d"), dict)


def test_searches_that_find_something_new_are_never_stopped():
    turn = Turn(Conversation(ASHA))

    for number in range(10):
        assert isinstance(turn.call(SEARCH, found(f"R{number}"), q=str(number)), dict)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("something spicy under 300", "English"),
        ("Ich möchte bitte eine Suppe", "German"),
        ("mujhe paneer chahiye", "Hindi in Latin letters"),
        ("मुझे पनीर चाहिए", "Hindi or Marathi"),
        ("எனக்கு தோசை வேண்டும்", "Tamil"),
        ("Je voudrais une soupe", "French"),
        ("2 naan", None),
        ("paneer tikka", None),
    ],
)
def test_the_language_of_a_message(text: str, language: str | None):
    assert detect_language(text) == language


GERMAN = "Leider konnte ich keine Suppe finden. Möchten Sie etwas anderes?"


def test_only_a_clearly_different_language_is_an_error():
    assert is_other_language(GERMAN, "English")
    assert is_other_language(GERMAN, "Hindi or Marathi")
    assert is_other_language("माफ़ कीजिए, यह उपलब्ध नहीं है।", "English")
    for reply in (
        "Chole Bhature (Combo): 228.00 (ETA: 37 mins)",
        "Sorry, I found no soup. Would you like Rava Upma?",
        "Paneer Tikka, Dal ka Halwa",
    ):
        assert not is_other_language(reply, "English")
    assert not is_other_language("Yeh available nahi hai, kya aap naan lenge?", "Hindi or Marathi")
    assert not is_other_language(GERMAN, "German")


def test_the_conversation_follows_the_user_to_another_language():
    conversation = Conversation(ASHA)
    seen = []
    for text in (
        "2 naan",
        "I want a soup",
        "2 naan",
        "Ich möchte bitte eine Suppe",
        "poproszę zupę pomidorową z ryżem",  # Polish, which is not known here.
        "I want it in Hindi please",
        "and a naan for me",
    ):
        conversation.remember_language(text)
        seen.append(conversation.language)

    assert seen == [None, "English", "English", "German", None, None, None]


@pytest.fixture
def chat(api: TestClient, saved_catalog):
    """Talk to a model that gives these answers."""

    def start(*answers: Message, **profile) -> tuple[Chat, MockProvider]:
        model = MockProvider(*answers)
        return Chat(api, model, **profile), model

    return start


def search(**filters) -> Message:
    return uses(SEARCH, **filters)


@pytest.mark.integration
def test_a_stubborn_model_is_made_to_answer(chat):
    answer = "There is no sushi here. Would you like Plain Rice?"
    tries = [search(q=f"sushi {word}") for word in ("roll", "box", "set", "bowl", "plate")]
    user, model = chat(search(q="sushi"), *tries[:4], says(answer))

    reply = user.say("I want sushi")

    assert (reply["status"], reply["reply"]) == ("answered", answer)
    # One real search, three that cannot find anything, and one after it was told to stop.
    assert codes(reply) == [None] + ["repeated_call"] * 3 + ["too_many_calls"]
    assert "offer one alternative" in results(model.requests[1])[0]["note"]
    assert "searched enough" in model.requests[4].messages[0].content
    assert model.requests[4].tools and model.requests[5].tools == ()


@pytest.mark.integration
def test_the_last_step_is_always_an_answer(chat):
    # Every search is new here, so only the number of steps ends them.
    searches = [search(max_price=price) for price in range(400, 330, -10)]
    user, model = chat(MENU, *searches[:3], says("Plain Rice is the best that I found."))
    user.use_models(model, agent_max_model_calls=5)

    reply = user.say("What is good here?")

    assert (reply["status"], reply["model_calls"]) == ("answered", 5)
    assert "last step" in model.requests[4].messages[0].content


@pytest.mark.integration
def test_without_any_answer_the_user_still_learns_what_happened(chat):
    user, model = chat(*[search(q=f"sushi{'i' * n}") for n in range(12)])

    reply = user.say("I want sushi")

    assert reply["status"] == "step_limit"  # Never hidden as an answer.
    assert "found no open restaurant" in reply["reply"]
    assert "Your cart has not changed" in reply["reply"]


@pytest.mark.integration
def test_an_answer_in_another_language_is_asked_for_again_once(chat):
    user, model = chat(says(GERMAN), says("Sorry, I found no soup."))
    assert user.say("I want a soup")["reply"] == "Sorry, I found no soup."
    assert "Give the same answer in English" in model.requests[1].messages[0].content
    assert GERMAN not in str(model.requests[1].messages)

    user, model = chat(says(GERMAN), says(GERMAN), says("unused"))
    assert user.say("I want a soup")["reply"] == GERMAN  # Better than no answer.
    assert len(model.requests) == 2

    user, model = chat(says(GERMAN))
    assert user.say("Ich möchte bitte eine Suppe")["reply"] == GERMAN
    assert len(model.requests) == 1


@pytest.mark.integration
def test_the_model_knows_the_budget_but_only_code_enforces_it(chat):
    user, model = chat(
        MENU,
        uses("add_to_cart", dish_id="D9001", quantity=10),
        uses("add_to_cart", dish_id="D9001", quantity=4),
        says("10 are above your budget of ₹400. How many do you want?"),
        uses("add_to_cart", dish_id="D9001"),
        says("I added 4."),
    )
    user.patch_profile(budget="400")

    reply = user.say("Order 10 rice for the office")

    # Fewer than the user asked for is not the model's decision.
    assert codes(reply) == [None, "over_budget", "over_budget"]
    assert user.quantities() == {}
    user.say("just 4 then")
    assert user.quantities() == {"D9001": 4}
    assert "a budget of 400.00 rupees" in model.requests[1].messages[0].content


def test_a_note_keeps_the_result():
    turn = Turn(Conversation(uuid.uuid4()))
    call = ToolCall("1", SEARCH, {"q": "x"})
    text = turn.guard.record(call, {"q": "x"}, ToolResult('{"total":0}', data=found())).text

    assert json.loads(text)["total"] == 0
    assert "Tell the user what is not available" in json.loads(text)["note"]
