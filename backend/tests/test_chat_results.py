"""What the user is shown next to an answer. It must come from the tools, not from the model."""

import pytest
from fastapi.testclient import TestClient

from app.llm.mock import MockProvider
from tests.test_chat import MENU, add, says, uses
from tests.test_chat_stream import Listener

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


def names(reply: dict) -> list[str]:
    return [dish["name"] for dish in reply["results"]["dishes"]]


def ask(api: TestClient, *answers, text: str = "What is there?", **options) -> dict:
    return Listener(api, MockProvider(*answers), **options).say(text)


def test_a_found_dish_has_every_detail_from_the_menu(api: TestClient) -> None:
    menu = uses("get_menu", restaurant_id="R901", q="noodles")
    reply = ask(api, menu, says("Try the Chicken Noodles."))

    [dish] = reply["results"]["dishes"]
    assert dish == {
        "id": "D9004",
        "name": "Chicken Noodles",
        "restaurant": "Spice Corner",
        "veg_type": "nonveg",
        "jain_friendly": False,
        "spice_level": 2,
        "allergens": ["gluten", "soy"],
        "price": "250.00",
        "prep_minutes": 25,
        "rating": "4.5",
        "eta_minutes": 25,
        "is_named": True,
    }
    assert reply["results"]["total_dishes"] == 1
    assert reply["results"]["cart"] is None


def test_named_dishes_come_first_and_invented_ones_never(api: TestClient) -> None:
    reply = ask(api, MENU, says("I like the **Prawn Fry**, plain  rice and Golden Lobster."))

    assert set(names(reply)[:2]) == {"Prawn Fry", "Plain Rice"}
    assert [dish["is_named"] for dish in reply["results"]["dishes"]] == [True] * 2 + [False] * 5
    assert "Golden Lobster" not in names(reply)


def test_only_the_model_talking_shows_nothing(api: TestClient) -> None:
    results = ask(api, says("Chicken Noodles are great."))["results"]

    assert (results["dishes"], results["cart"], results["refusals"]) == ([], None, [])
    assert results["found_nothing"] is False


def test_an_empty_search(api: TestClient) -> None:
    search = uses("search_restaurants", q="sushi", diet="veg", allergens=["egg"])
    results = ask(api, search, says("Nothing."))["results"]

    assert (results["found_nothing"], results["dishes"]) == (True, [])
    assert results["restrictions"] == {"diets": ["nonveg", "veg"], "allergens": ["egg"]}


def test_dishes_from_before_a_new_restriction_are_not_shown(api: TestClient) -> None:
    strict = uses("get_menu", restaurant_id="R901", allergens=["soy"])
    reply = ask(api, MENU, strict, says("Chicken Noodles or Plain Rice."))

    assert "Chicken Noodles" not in names(reply)
    assert names(reply)[0] == "Plain Rice"
    assert reply["results"]["total_dishes"] == 6


def test_an_allergy_that_cannot_be_checked_hides_every_dish(api: TestClient) -> None:
    # Only the model understood it, after it had read a menu.
    sesame = uses("get_menu", restaurant_id="R901", allergens=["sesame"])
    reply = ask(api, MENU, sesame, says("Plain Rice."))

    assert reply["results"]["dishes"] == []
    assert [refusal["code"] for refusal in reply["results"]["refusals"]] == [
        "allergy_not_verifiable"
    ]


def test_an_allergy_that_is_refused_without_a_tool(api: TestClient) -> None:
    results = ask(api, text="I am allergic to sesame, find rice")["results"]

    assert results["refusals"] == [
        {"tool": None, "code": "allergy_not_verifiable", "detail": None}
    ]


def test_the_cart_is_what_the_tool_returned_whatever_the_model_says(api: TestClient) -> None:
    user = Listener(
        api, MockProvider(MENU, add("D9004", quantity=9), says("I added one for ₹250."))
    )
    user.add("D9004")

    cart = user.say("A feast")["results"]["cart"]

    assert cart["changes"] == [{"action": "add", "name": "Chicken Noodles", "quantity": 9}]
    [item] = cart["items"]
    assert (item["quantity"], item["line_total"], cart["total"]) == (10, "2500.00", "2500.00")
    now = user.send("GET").json()
    assert (now["version"], now["total"]) == (cart["version"], cart["total"])


def test_every_kind_of_cart_change(api: TestClient) -> None:
    model = MockProvider(
        MENU,
        add("D9004"),
        add("D9001", action="set", quantity=3),
        add("D9001", quantity=2),
        add("D9001", action="set", quantity=3),
        uses("add_to_cart", action="remove", dish_id="D9004"),
        uses("add_to_cart", action="clear"),
        says("Done."),
    )
    results = Listener(api, model).say("Change it")["results"]

    # The first "set" is refused, because that dish is not in the cart yet.
    assert [tuple(change.values()) for change in results["cart"]["changes"]] == [
        ("add", "Chicken Noodles", 1),
        ("add", "Plain Rice", 2),
        ("set", "Plain Rice", 3),
        ("remove", "Chicken Noodles", None),
        ("clear", None, None),
    ]
    assert (results["cart"]["items"], results["cart"]["restaurant"]) == ([], None)


def test_looking_at_the_cart_is_not_a_change(api: TestClient) -> None:
    user = Listener(api, MockProvider(uses("view_cart"), says("Here it is.")))
    user.add("D9001", 2)

    cart = user.say("Show my cart")["results"]["cart"]

    assert (cart["changes"], cart["total"], cart["broken_limit"]) == ([], "200.00", None)


def test_a_limit_from_the_conversation_that_the_cart_breaks(api: TestClient) -> None:
    model = MockProvider(MENU, add("D9004", quantity=2), says("Added."))

    cart = Listener(api, model).say("Noodles under 400")["results"]["cart"]

    assert (cart["total"], cart["broken_limit"]) == ("500.00", "400")


def test_refusals_say_why_without_internal_ids(api: TestClient) -> None:
    model = MockProvider(MENU, add("D9004", quantity=2), add("D9004", quantity=3), says("Sorry"))
    user = Listener(api, model)
    user.patch_profile(budget=300)

    results = user.say("Add noodles")["results"]

    assert results["cart"] is None
    assert [(item["tool"], item["code"]) for item in results["refusals"]] == [
        ("add_to_cart", "over_budget")
    ] * 2
    assert "₹500.00 is over your budget of ₹300.00" in results["refusals"][0]["detail"]

    user.use_models(MockProvider(MENU, add("D9011"), says("Sorry")))
    user.id = None
    user.add("D9001")
    # A dish that was never on a menu is a matter between Genie and its tools.
    assert user.say("Add salad")["results"]["refusals"] == []


def test_a_refusal_with_an_id_has_no_detail(api: TestClient) -> None:
    other = uses("get_menu", restaurant_id="R902")
    user = Listener(api, MockProvider(other, add("D9011"), says("Sorry")))
    user.add("D9001")

    assert user.say("Add salad")["results"]["refusals"] == [
        {"tool": "add_to_cart", "code": "different_restaurant", "detail": None}
    ]


def test_a_reloaded_page_gets_the_same_results(api: TestClient) -> None:
    user = Listener(api, MockProvider(MENU, add("D9001"), says("Added."), says("Hello")))
    first = user.events("Add rice")[-1][1]
    second = user.say("Hi")

    messages = user.read().json()["messages"]

    assert [message["results"] for message in messages] == [
        None,
        first["results"],
        None,
        second["results"],
    ]


def test_an_order_question_leaks_nothing_private(api: TestClient) -> None:
    user = Listener(api, MockProvider())
    user.patch_profile(delivery_address="12 Test Road")
    user.add("D9001")

    reply = user.review()

    assert reply["question"] is not None
    assert "12 Test Road" not in str(reply["results"])
    assert "confirmation" not in str(reply["results"])


def test_the_model_never_gets_the_results(api: TestClient) -> None:
    model = MockProvider(MENU, says("Plain Rice."), says("Hello"))
    user = Listener(api, model)
    user.say("What is there?")
    user.say("Hi")

    assert "is_named" not in str(model.requests[-1])


def test_a_placed_order_is_shown_as_the_server_saved_it(api: TestClient) -> None:
    user = Listener(api, MockProvider())
    user.patch_profile(delivery_address="12 Test Road")
    user.add("D9004", 9)

    assert user.review()["results"]["order"] is None
    first = user.say("yes")
    assert first["question"]["step"] == 2
    assert first["results"]["order"] is None  # The first approval places nothing.
    placed = user.say("yes")["results"]["order"]

    [saved] = user.orders()
    assert placed == {
        "id": saved["id"],
        "restaurant": "Spice Corner",
        "items": saved["items"],
        "total": "2250.00",
        "eta_minutes": saved["eta_minutes"],
    }
    # A reloaded page still leads to the order.
    assert user.read().json()["messages"][-1]["results"]["order"] == placed


def test_a_refused_order_is_not_shown_as_placed(api: TestClient) -> None:
    user = Listener(api, MockProvider())
    user.add("D9001")
    user.review()
    user.add("D9001")  # The approval was for another cart.

    assert user.say("yes")["results"]["order"] is None
    assert user.orders() == []
