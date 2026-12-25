from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.cart import MAX_QUANTITY
from app.db.models import Cart, Dish, Restaurant
from tests.support import INJECTION, Diner

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]

EMPTY = {
    "version": 0,
    "restaurant": None,
    "items": [],
    "total": "0.00",
    "budget": None,
    "problems": [],
}


class Customer(Diner):
    """A user in Pune who sends their own token with each cart request."""

    def send(self, method: str, path: str = "", body: object = None) -> Response:
        return self._api.request(method, f"/api/cart{path}", json=body, headers=self._headers)

    def add(self, dish_id: str, quantity: int = 1) -> Response:
        return self.send("POST", "/items", {"dish_id": dish_id, "quantity": quantity})

    def set(self, dish_id: str, quantity: int) -> Response:
        return self.send("PATCH", f"/items/{dish_id}", {"quantity": quantity})

    def remove(self, dish_id: str) -> Response:
        return self.send("DELETE", f"/items/{dish_id}")

    def clear(self) -> Response:
        return self.send("DELETE")

    def cart(self) -> dict:
        response = self.send("GET")
        assert response.status_code == 200
        return response.json()

    def quantities(self) -> dict[str, int]:
        return {item["dish_id"]: item["quantity"] for item in self.cart()["items"]}


@pytest.fixture
def alice(api: TestClient) -> Customer:
    return Customer(api)


def assert_refused(response: Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["code"]) == (status, code), response.text


def change_catalog(api: TestClient, statement: object) -> None:
    with Session(api.app.state.db_engine) as session:
        session.execute(statement)
        session.commit()


# Contract and lifecycle


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ""),
        ("DELETE", ""),
        ("POST", "/items"),
        ("PATCH", "/items/D9001"),
        ("DELETE", "/items/D9001"),
    ],
)
def test_a_token_is_required(api: TestClient, method: str, path: str) -> None:
    assert api.request(method, f"/api/cart{path}").status_code == 401


def test_new_user_has_an_empty_cart(api: TestClient, alice: Customer) -> None:
    assert alice.cart() == EMPTY
    assert alice.send("GET").headers["Cache-Control"] == "no-store"
    with Session(api.app.state.db_engine) as session:  # Reading does not write.
        assert session.scalar(select(func.count()).select_from(Cart)) == 0


def test_adding_dishes(alice: Customer) -> None:
    alice.add("D9003", 2)
    response = alice.add("D9001")

    assert response.status_code == 200
    assert response.json() == {
        "version": 2,
        "restaurant": {"id": "R901", "name": "Spice Corner", "is_open": True},
        "items": [
            {
                "dish_id": "D9001",
                "name": "Plain Rice",
                "unit_price": "100.00",
                "quantity": 1,
                "line_total": "100.00",
            },
            {
                "dish_id": "D9003",
                "name": "Egg Curry",
                "unit_price": "150.00",
                "quantity": 2,
                "line_total": "300.00",
            },
        ],
        "total": "400.00",
        "budget": None,
        "problems": [],
    }
    assert alice.cart() == response.json()
    assert INJECTION not in response.text


def test_quantity_defaults_to_one(alice: Customer) -> None:
    assert alice.send("POST", "/items", {"dish_id": "D9001"}).status_code == 200
    assert alice.quantities() == {"D9001": 1}


def test_repeated_additions_are_summed(alice: Customer) -> None:
    alice.add("D9001", 2)
    alice.add("D9001", 3)
    assert alice.quantities() == {"D9001": 5}


def test_updating_replaces_the_quantity(alice: Customer) -> None:
    alice.add("D9001", 5)
    assert alice.set("D9001", 2).json()["total"] == "200.00"
    assert alice.quantities() == {"D9001": 2}


def test_removing_a_dish(alice: Customer) -> None:
    alice.add("D9001")
    alice.add("D9003")

    cart = alice.remove("D9001").json()
    assert [item["dish_id"] for item in cart["items"]] == ["D9003"]
    assert cart["restaurant"]["id"] == "R901"

    assert alice.remove("D9003").json() == EMPTY | {"version": 4}


def test_clearing_allows_another_restaurant(alice: Customer) -> None:
    alice.add("D9001")
    alice.add("D9003")

    assert alice.clear().json() == EMPTY | {"version": 3}
    assert alice.add("D9012").json()["restaurant"]["id"] == "R902"


def test_removing_the_last_dish_allows_another_restaurant(alice: Customer) -> None:
    alice.add("D9001")
    alice.remove("D9001")
    assert alice.add("D9012").status_code == 200


def test_version_changes_only_when_the_items_do(alice: Customer) -> None:
    def version(response: Response) -> int:
        return response.json()["version"]

    assert version(alice.clear()) == 0  # Already empty.
    assert version(alice.add("D9001")) == 1
    assert version(alice.set("D9001", 1)) == 1  # The same quantity.
    assert version(alice.set("D9001", 2)) == 2
    assert alice.add("D9999").status_code == 404
    assert alice.cart()["version"] == 2
    assert version(alice.clear()) == 3
    assert version(alice.clear()) == 3
    # A cart that looks the same as an earlier one still has a new version.
    assert version(alice.add("D9001")) == 4


# Invalid requests


@pytest.mark.parametrize("quantity", [0, -1, MAX_QUANTITY + 1, 1.5, "2", True, None])
def test_invalid_quantities_are_rejected(alice: Customer, quantity: object) -> None:
    alice.add("D9001")
    assert alice.add("D9003", quantity).status_code == 422
    assert alice.set("D9001", quantity).status_code == 422
    assert alice.quantities() == {"D9001": 1}


def test_repeated_additions_cannot_pass_the_limit(alice: Customer) -> None:
    assert alice.add("D9001", MAX_QUANTITY).status_code == 200
    assert_refused(alice.add("D9001"), 409, "quantity_limit")
    assert alice.quantities() == {"D9001": MAX_QUANTITY}


def test_unknown_dishes(alice: Customer) -> None:
    assert_refused(alice.add("D9999"), 404, "dish_not_found")
    assert_refused(alice.set("D9001", 1), 404, "not_in_cart")
    assert_refused(alice.remove("D9001"), 404, "not_in_cart")
    assert alice.cart() == EMPTY


@pytest.mark.parametrize("dish_id", ["", "9001", "d9001", "R901", "D9001\n", "D90011"])
def test_malformed_dish_ids_are_rejected(alice: Customer, dish_id: str) -> None:
    assert alice.add(dish_id).status_code == 422


@pytest.mark.parametrize(
    "extra", [{"price": 1}, {"ignore_allergens": True}, {"user_id": "x"}, {"restaurant_id": "R1"}]
)
def test_unknown_fields_are_rejected(alice: Customer, extra: dict[str, object]) -> None:
    assert alice.send("POST", "/items", {"dish_id": "D9001"} | extra).status_code == 422


def test_closed_restaurant(api: TestClient, alice: Customer) -> None:
    assert_refused(alice.add("D9021"), 409, "restaurant_closed")

    alice.add("D9001")
    change_catalog(api, update(Restaurant).where(Restaurant.id == "R901").values(is_open=False))

    assert [problem["code"] for problem in alice.cart()["problems"]] == ["restaurant_closed"]
    assert_refused(alice.add("D9001"), 409, "restaurant_closed")
    assert_refused(alice.set("D9001", 2), 409, "restaurant_closed")
    assert alice.remove("D9001").status_code == 200


def test_dishes_from_two_restaurants(alice: Customer) -> None:
    alice.add("D9001")
    before = alice.cart()

    assert_refused(alice.add("D9012"), 409, "different_restaurant")
    assert alice.cart() == before


# Diet and allergens


@pytest.mark.parametrize(
    ("diet", "allowed", "refused"),
    [
        ("veg", "D9002", "D9003"),
        ("jain", "D9001", "D9002"),
        ("eggetarian", "D9003", "D9004"),
        ("nonveg", "D9004", None),
    ],
)
def test_diet_is_enforced(api: TestClient, diet: str, allowed: str, refused: str | None) -> None:
    customer = Customer(api, diet)
    if refused is not None:
        response = customer.add(refused)
        assert_refused(response, 409, "dish_not_allowed")
        assert response.json()["detail"] == f"{refused} does not suit your {diet} diet"
    assert customer.add(allowed).status_code == 200


@pytest.mark.parametrize(
    ("allergen", "dish_id"),
    [
        ("dairy", "D9002"),
        ("egg", "D9003"),
        ("gluten", "D9004"),
        ("soy", "D9004"),
        ("peanut", "D9005"),
        ("shellfish", "D9006"),
        ("tree_nut", "D9007"),
    ],
)
def test_allergens_are_enforced(api: TestClient, allergen: str, dish_id: str) -> None:
    customer = Customer(api, allergens=[allergen])

    response = customer.add(dish_id)

    assert_refused(response, 409, "dish_not_allowed")
    assert allergen in response.json()["detail"]
    assert customer.cart() == EMPTY


def test_new_allergy_is_applied_to_dishes_already_in_the_cart(alice: Customer) -> None:
    alice.add("D9001")
    alice.add("D9005", 2)
    alice.patch_profile(allergens=["peanut"])

    cart = alice.cart()
    # The dish stays, so that nothing disappears without the user knowing.
    assert alice.quantities() == {"D9001": 1, "D9005": 2}
    assert cart["problems"] == [
        {
            "code": "dish_not_allowed",
            "message": "D9005 contains peanut, which your profile says to avoid",
            "dish_id": "D9005",
        }
    ]
    assert_refused(alice.add("D9005"), 409, "dish_not_allowed")
    assert_refused(alice.set("D9005", 1), 409, "dish_not_allowed")

    assert alice.remove("D9005").json()["problems"] == []


def test_new_diet_is_applied_to_dishes_already_in_the_cart(alice: Customer) -> None:
    alice.add("D9004")
    alice.patch_profile(diet="veg")

    [problem] = alice.cart()["problems"]
    assert (problem["code"], problem["dish_id"]) == ("dish_not_allowed", "D9004")
    assert alice.clear().json()["problems"] == []


@pytest.mark.parametrize("missing", ["diet", "allergens"])
def test_unstated_restrictions_block_changes(alice: Customer, missing: str) -> None:
    alice.add("D9001", 2)
    alice.patch_profile(**{missing: None})

    [problem] = alice.cart()["problems"]
    assert problem["code"] == "profile_incomplete"
    assert missing in problem["message"]
    assert alice.add("D9001").status_code == 409
    assert alice.set("D9001", 1).status_code == 409
    assert alice.quantities() == {"D9001": 2}
    assert alice.remove("D9001").status_code == 200


# Money


def test_totals_are_exact(api: TestClient, alice: Customer) -> None:
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price=Decimal("0.10")))
    change_catalog(api, update(Dish).where(Dish.id == "D9003").values(price=Decimal("33.33")))

    alice.add("D9001", 3)  # 0.1 * 3 is 0.30000000000000004 in floating point.
    cart = alice.add("D9003", 7).json()

    assert [item["line_total"] for item in cart["items"]] == ["0.30", "233.31"]
    assert cart["total"] == "233.61"


def test_totals_follow_the_current_price(api: TestClient, alice: Customer) -> None:
    alice.patch_profile(budget=250)
    alice.add("D9001", 2)
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price=130))

    cart = alice.cart()

    assert cart["total"] == "260.00"
    assert [problem["code"] for problem in cart["problems"]] == ["over_budget"]


def test_budget_limits_the_whole_cart(alice: Customer) -> None:
    alice.patch_profile(budget=300)
    alice.add("D9001", 2)

    response = alice.add("D9003")  # 200 + 150
    assert_refused(response, 409, "over_budget")
    assert response.json()["detail"] == "The total of ₹350.00 is over your budget of ₹300.00"
    assert_refused(alice.set("D9001", 4), 409, "over_budget")
    assert alice.quantities() == {"D9001": 2}

    cart = alice.add("D9001").json()  # Exactly 300 is allowed.
    assert (cart["total"], cart["budget"], cart["problems"]) == ("300.00", "300.00", [])


def test_lowering_the_budget_still_allows_a_smaller_cart(alice: Customer) -> None:
    alice.add("D9001", 5)
    alice.patch_profile(budget=250)

    assert [problem["code"] for problem in alice.cart()["problems"]] == ["over_budget"]
    assert_refused(alice.set("D9001", 6), 409, "over_budget")
    assert alice.set("D9001", 3).json()["total"] == "300.00"  # Smaller, but still over.
    assert alice.set("D9001", 2).json()["problems"] == []


# Isolation and simultaneous changes


def test_users_have_separate_carts(api: TestClient, alice: Customer) -> None:
    bob = Customer(api)
    alice.add("D9001", 2)

    assert bob.cart() == EMPTY
    assert_refused(bob.set("D9001", 1), 404, "not_in_cart")
    assert_refused(bob.remove("D9001"), 404, "not_in_cart")
    bob.add("D9012")
    bob.clear()

    assert alice.quantities() == {"D9001": 2}
    assert alice.cart()["version"] == 1


def in_parallel(actions: list) -> list[Response]:
    with ThreadPoolExecutor(len(actions)) as pool:
        futures = [pool.submit(action) for action in actions]
        return [future.result() for future in futures]


def statuses(responses: list[Response]) -> list[int]:
    return sorted(response.status_code for response in responses)


def test_parallel_additions_are_all_counted(alice: Customer) -> None:
    responses = in_parallel([lambda: alice.add("D9001")] * 12)

    assert statuses(responses) == [200] * 12
    assert alice.quantities() == {"D9001": 12}
    # Each change had its own version, so none was based on out-of-date items.
    assert sorted(response.json()["version"] for response in responses) == list(range(1, 13))


def test_parallel_additions_respect_the_budget(alice: Customer) -> None:
    alice.patch_profile(budget=500)

    responses = in_parallel([lambda: alice.add("D9001")] * 12)

    assert statuses(responses) == [200] * 5 + [409] * 7
    assert alice.cart()["total"] == "500.00"


def test_parallel_additions_respect_the_quantity_limit(alice: Customer) -> None:
    responses = in_parallel([lambda: alice.add("D9001", 5)] * 8)

    assert statuses(responses) == [200] * 4 + [409] * 4
    assert alice.quantities() == {"D9001": MAX_QUANTITY}


def test_parallel_additions_use_one_restaurant(alice: Customer) -> None:
    dishes = ["D9001", "D9012"] * 6

    responses = in_parallel([lambda dish=dish: alice.add(dish) for dish in dishes])

    assert statuses(responses) == [200] * 6 + [409] * 6
    [(dish_id, quantity)] = alice.quantities().items()
    assert dish_id in dishes
    assert quantity == 6


def test_parallel_changes_of_every_kind_leave_a_consistent_cart(alice: Customer) -> None:
    actions = [
        lambda: alice.add("D9001"),
        lambda: alice.add("D9003", 2),
        lambda: alice.set("D9001", 4),
        lambda: alice.remove("D9003"),
        lambda: alice.add("D9012"),
        alice.clear,
    ] * 3

    responses = in_parallel(actions)

    assert set(statuses(responses)) <= {200, 404, 409}
    cart = alice.cart()
    expected = sum(Decimal(item["unit_price"]) * item["quantity"] for item in cart["items"])
    assert Decimal(cart["total"]) == expected
    assert (cart["restaurant"] is None) == (cart["items"] == [])
