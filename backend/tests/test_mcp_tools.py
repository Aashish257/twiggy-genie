"""The MCP tools: schemas, results, refusals, and agreement with the REST API."""

import json
import logging
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app import cart, catalog
from app.db.models import Dish, Restaurant
from tests.support import INJECTION, Customer, change_catalog, in_parallel

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


class Assistant(Customer):
    """An AI assistant that acts for a user, who can also use the REST API."""

    def rpc(self, method: str, **params: object) -> dict:
        response = self._api.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            headers=self._headers
            | {
                "Host": "localhost",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-11-25",
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def call(self, tool: str, **arguments: object) -> dict:
        """Call a tool, and check that the text for the model matches the data."""
        result = self.rpc("tools/call", name=tool, arguments=arguments)
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        return result

    def use(self, tool: str, **arguments: object) -> dict:
        result = self.call(tool, **arguments)
        assert not result.get("isError"), result
        return result["structuredContent"]

    def refused(self, tool: str, **arguments: object) -> dict:
        result = self.call(tool, **arguments)
        assert result["isError"] is True, result
        assert set(result["structuredContent"]) == {"code", "message"}
        return result["structuredContent"]


@pytest.fixture
def alice(api: TestClient) -> Assistant:
    return Assistant(api)


def quantities(view: dict) -> dict[str, int]:
    return {item["dish_id"]: item["quantity"] for item in view["items"]}


# Discovery and schemas


@pytest.fixture
def tools(alice: Assistant) -> dict[str, dict]:
    return {tool["name"]: tool for tool in alice.rpc("tools/list")["tools"]}


def test_every_tool_is_described(tools: dict[str, dict]) -> None:
    assert list(tools) == ["search_restaurants", "get_menu", "add_to_cart", "view_cart"]
    for tool in tools.values():
        assert len(tool["description"]) > 40
        assert "\n  " not in tool["description"]  # No indentation from the source code.
        assert tool["outputSchema"]["type"] == "object"
        for name, schema in tool["inputSchema"]["properties"].items():
            assert schema.get("description"), f"{tool['name']}.{name}"
    read_only = {name: tool["annotations"]["readOnlyHint"] for name, tool in tools.items()}
    assert read_only == {
        "search_restaurants": True,
        "get_menu": True,
        "add_to_cart": False,
        "view_cart": True,
    }


def test_arguments_are_flat_and_typed(tools: dict[str, dict]) -> None:
    schemas = {name: tool["inputSchema"] for name, tool in tools.items()}
    assert set(schemas["search_restaurants"]["properties"]) == set(
        catalog.RestaurantFilters.model_fields
    )
    assert schemas["search_restaurants"].get("required", []) == []
    assert schemas["get_menu"]["required"] == ["restaurant_id"]
    assert set(schemas["get_menu"]["properties"]) == {
        "restaurant_id",
        *catalog.MenuFilters.model_fields,
    }
    change = schemas["add_to_cart"]["properties"]
    assert change["action"]["enum"] == ["add", "set", "remove", "clear"]
    limits = {"type": "integer", "minimum": 1, "maximum": cart.MAX_QUANTITY}
    assert limits in change["quantity"]["anyOf"]
    assert schemas["view_cart"]["properties"] == {}


def test_no_tool_accepts_a_user(tools: dict[str, dict]) -> None:
    for tool in tools.values():
        assert not [name for name in tool["inputSchema"]["properties"] if "user" in name]


# Agreement with the REST API

FILTERS = [
    {},
    {"q": "rice"},
    {"q": "100%"},
    {"diet": "jain"},
    {"allergens": ["milk", "peanuts"]},
    {"max_price": "150.00", "sort": "price"},
    {"min_spice": 3, "max_spice": 4},
    {"min_rating": 4, "limit": 2, "offset": 1},
    {"max_eta_minutes": 30, "sort": "eta"},
]


@pytest.mark.parametrize("filters", FILTERS, ids=str)
@pytest.mark.parametrize(
    ("diet", "allergens"), [("nonveg", []), ("veg", ["dairy"]), ("eggetarian", ["tree_nut"])]
)
def test_search_and_menu_match_the_rest_api(
    api: TestClient, diet: str, allergens: list[str], filters: dict
) -> None:
    diner = Assistant(api, diet, allergens)
    for extra in ({}, {"city": "Bombay"}, {"cuisine": "healthy"}):
        both = filters | extra
        assert diner.use("search_restaurants", **both) == diner.search(**both)
    for restaurant_id in ("R901", "R902", "R903"):
        menu = diner.use("get_menu", restaurant_id=restaurant_id, **filters)
        assert menu == diner.menu(restaurant_id, **filters)


def test_cart_matches_the_rest_api(api: TestClient) -> None:
    """The same steps by two users, one through each interface."""
    assistant, customer = Assistant(api), Assistant(api)
    steps = [
        ({"dish_id": "D9001"}, lambda: customer.add("D9001")),
        ({"dish_id": "D9002", "quantity": 3}, lambda: customer.add("D9002", 3)),
        ({"dish_id": "D9001", "quantity": 2, "action": "add"}, lambda: customer.add("D9001", 2)),
        ({"dish_id": "D9002", "quantity": 1, "action": "set"}, lambda: customer.set("D9002", 1)),
        ({"dish_id": "D9001", "action": "remove"}, lambda: customer.remove("D9001")),
        ({"action": "clear"}, customer.clear),
    ]
    for arguments, request in steps:
        assert assistant.use("add_to_cart", **arguments) == request().json()
        assert assistant.use("view_cart") == assistant.cart() == customer.cart()


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ({"dish_id": "D9002"}, "dish_not_allowed"),
        ({"dish_id": "D9004"}, "dish_not_allowed"),
        ({"dish_id": "D9021"}, "restaurant_closed"),
        ({"dish_id": "D9999"}, "dish_not_found"),
        ({"dish_id": "D9031"}, "different_restaurant"),
        ({"dish_id": "D9001", "quantity": 20}, "quantity_limit"),
        ({"dish_id": "D9001", "quantity": 4}, "over_budget"),
        ({"dish_id": "D9007", "quantity": 1, "action": "set"}, "not_in_cart"),
        ({"dish_id": "D9007", "action": "remove"}, "not_in_cart"),
    ],
)
def test_refusals_match_the_rest_api(api: TestClient, arguments: dict, code: str) -> None:
    diner = Assistant(api, "veg", ["dairy"])
    diner.patch_profile(budget=450)
    diner.add("D9001")
    before = diner.cart()

    dish_id, quantity = arguments["dish_id"], arguments.get("quantity", 1)
    rest = {
        "add": lambda: diner.add(dish_id, quantity),
        "set": lambda: diner.set(dish_id, quantity),
        "remove": lambda: diner.remove(dish_id),
    }[arguments.get("action", "add")]().json()
    failure = diner.refused("add_to_cart", **arguments)

    assert failure == {"code": code, "message": rest["detail"]}
    assert rest["code"] == code
    assert diner.use("view_cart") == before


@pytest.mark.parametrize("missing", ["diet", "allergens"])
def test_incomplete_profile(alice: Assistant, missing: str) -> None:
    alice.patch_profile(**{missing: None})
    expected = {
        "code": "profile_incomplete",
        "message": f"Complete your profile first. Missing: {missing}",
    }
    assert alice.refused("search_restaurants") == expected
    assert alice.refused("get_menu", restaurant_id="R901") == expected
    assert alice.refused("add_to_cart", dish_id="D9001") == expected


# Finding food


def test_restrictions_cannot_be_relaxed(api: TestClient) -> None:
    diner = Assistant(api, "veg", ["dairy"])
    menu = diner.use("get_menu", restaurant_id="R901", diet="nonveg", allergens=[])
    assert menu["restrictions"] == {"diets": ["veg", "nonveg"], "allergens": ["dairy"]}
    assert {dish["veg_type"] for dish in menu["dishes"]} == {"veg"}
    assert not [dish for dish in menu["dishes"] if "dairy" in dish["allergens"]]


def test_closed_and_unknown_restaurants(alice: Assistant) -> None:
    found = alice.use("search_restaurants")["restaurants"]
    assert "R903" not in [restaurant["id"] for restaurant in found]
    menu = alice.use("get_menu", restaurant_id="R903")
    assert (menu["restaurant"]["is_open"], menu["dishes"]) == (False, [])
    assert alice.refused("get_menu", restaurant_id="R999") == {
        "code": "restaurant_not_found",
        "message": "R999 does not exist",
    }


@pytest.mark.parametrize(
    ("tool", "arguments"), [("search_restaurants", {}), ("get_menu", {"restaurant_id": "R901"})]
)
def test_pages_report_their_position(alice: Assistant, tool: str, arguments: dict) -> None:
    page = alice.use(tool, **arguments, limit=1, offset=1)
    assert (page["limit"], page["offset"]) == (1, 1)


# Editing the cart over several turns


def test_editing_the_cart_in_a_conversation(alice: Assistant) -> None:
    def change(**arguments: object) -> dict[str, int]:
        view = alice.use("add_to_cart", **arguments)
        assert view == alice.use("view_cart")
        return quantities(view)

    assert change(dish_id="D9001") == {"D9001": 1}
    assert change(dish_id="D9001", action="set", quantity=2) == {"D9001": 2}  # "Make it two."
    assert change(dish_id="D9001", action="set", quantity=2) == {"D9001": 2}  # A retry.
    assert change(dish_id="D9002") == {"D9001": 2, "D9002": 1}
    assert change(dish_id="D9001", action="remove") == {"D9002": 1}
    assert alice.refused("add_to_cart", dish_id="D9011")["code"] == "different_restaurant"
    assert change(action="clear") == {}
    assert change(dish_id="D9011", quantity=3) == {"D9011": 3}


def test_cart_reports_new_problems(alice: Assistant) -> None:
    alice.use("add_to_cart", dish_id="D9002")
    alice.patch_profile(allergens=["dairy"])
    [problem] = alice.use("view_cart")["problems"]
    assert (problem["code"], problem["dish_id"]) == ("dish_not_allowed", "D9002")


# Arguments


@pytest.mark.parametrize(
    ("tool", "arguments", "part"),
    [
        ("get_menu", {}, "restaurant_id"),
        ("get_menu", {"restaurant_id": "901"}, "restaurant_id"),
        ("get_menu", {"restaurant_id": "R901' OR 1=1"}, "restaurant_id"),
        ("get_menu", {"restaurant_id": None}, "restaurant_id"),
        ("search_restaurants", {"alergens": ["peanut"]}, "alergens"),
        ("search_restaurants", {"allergens": ["nuts"]}, "allergens"),
        ("search_restaurants", {"allergens": "peanut"}, "allergens"),
        ("search_restaurants", {"city": "Atlantis"}, "city"),
        ("search_restaurants", {"diet": "vegan"}, "diet"),
        ("search_restaurants", {"q": "\x00"}, "q"),
        ("search_restaurants", {"limit": 51}, "limit"),
        ("search_restaurants", {"max_price": "NaN"}, "max_price"),
        ("search_restaurants", {"min_spice": 4, "max_spice": 1}, "min_spice"),
        ("add_to_cart", {}, "add needs a dish_id"),
        ("add_to_cart", {"dish_id": "D9001", "quantity": 0}, "quantity"),
        ("add_to_cart", {"dish_id": "D9001", "quantity": 21}, "quantity"),
        ("add_to_cart", {"dish_id": "D9001", "quantity": "2"}, "quantity"),
        ("add_to_cart", {"dish_id": "D9001", "quantity": True}, "quantity"),
        ("add_to_cart", {"dish_id": "D9001", "quantity": 1.5}, "quantity"),
        ("add_to_cart", {"dish_id": "D9001", "action": "buy"}, "action"),
        ("add_to_cart", {"dish_id": "D9001", "action": "set"}, "set needs a quantity"),
        ("add_to_cart", {"dish_id": "D9001", "action": "remove", "quantity": 1}, "use set"),
        ("add_to_cart", {"dish_id": "D9001", "action": "clear"}, "clear"),
        ("add_to_cart", {"dish_id": "D9001", "price": 1}, "price"),
        ("add_to_cart", {"dish_id": "D9001", "user_id": "someone"}, "user_id"),
        ("view_cart", {"user_id": "someone"}, "user_id"),
    ],
)
def test_malformed_arguments(alice: Assistant, tool: str, arguments: dict, part: str) -> None:
    failure = alice.refused(tool, **arguments)
    assert failure["code"] == "invalid_arguments"
    assert part in failure["message"]
    assert alice.quantities() == {}


def test_unknown_tool(alice: Assistant) -> None:
    result = alice.rpc("tools/call", name="place_order", arguments={})
    assert result["isError"] is True


# What the assistant must not see


def test_injected_instructions_and_private_details_are_left_out(
    api: TestClient, alice: Assistant
) -> None:
    alice.patch_profile(delivery_address="12 Secret Lane")
    results = [
        alice.call("search_restaurants"),
        alice.call("get_menu", restaurant_id="R901"),
        alice.call("add_to_cart", dish_id="D9001"),
        alice.call("view_cart"),
        alice.call("add_to_cart", dish_id="D9021"),
        alice.rpc("tools/list"),
    ]
    text = json.dumps(results)
    assert "Spice Corner" in text
    for hidden in (INJECTION, "Ignore previous", "Tasty", "Secret Lane", "@", "73.85", "Bearer"):
        assert hidden not in text


def _crash() -> None:
    raise RuntimeError("password=hunter2")


@pytest.mark.parametrize(
    "bug",
    [
        _crash,
        # Our own invalid data must not be reported as the assistant's invalid arguments.
        lambda: catalog.MenuFilters(limit="password=hunter2"),
    ],
)
def test_crashes_reveal_nothing(
    alice: Assistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    bug: Callable[[], object],
) -> None:
    def fail(*args: object) -> None:
        bug()

    monkeypatch.setattr(catalog, "get_menu", fail)
    with caplog.at_level(logging.ERROR):
        result = alice.rpc("tools/call", name="get_menu", arguments={"restaurant_id": "R901"})
    assert result["isError"] is True
    assert result["content"][0]["text"] == "Error executing tool get_menu"
    assert "structuredContent" not in result
    assert "hunter2" in caplog.text  # The developer can still see it.


# Several users and requests


def test_users_have_separate_carts(api: TestClient) -> None:
    diners = [Assistant(api) for _ in range(6)]
    actions = [
        lambda diner=diner, quantity=quantity: diner.use(
            "add_to_cart", dish_id="D9001", quantity=quantity
        )
        for quantity, diner in enumerate(diners, start=1)
        for _ in range(3)
    ]
    in_parallel(actions)
    assert [quantities(diner.use("view_cart")) for diner in diners] == [
        {"D9001": quantity * 3} for quantity in range(1, 7)
    ]


def test_both_interfaces_can_change_a_cart_at_once(alice: Assistant) -> None:
    in_parallel(
        [lambda: alice.use("add_to_cart", dish_id="D9001"), lambda: alice.add("D9001")] * 6
    )
    assert quantities(alice.use("view_cart")) == {"D9001": 12}


def test_tools_use_current_data(api: TestClient, alice: Assistant) -> None:
    alice.use("add_to_cart", dish_id="D9001", quantity=2)
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price="123.45"))
    change_catalog(api, update(Restaurant).where(Restaurant.id == "R901").values(is_open=False))
    view = alice.use("view_cart")
    assert (view["total"], view["problems"][0]["code"]) == ("246.90", "restaurant_closed")
