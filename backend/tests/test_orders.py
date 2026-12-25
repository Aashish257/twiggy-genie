import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import cart, orders
from app.db.models import Cart, Dish, Order, OrderConfirmation, OrderItem, Restaurant, User
from tests.support import (
    INJECTION,
    LATITUDE,
    LONGITUDE,
    Customer,
    assert_refused,
    change_catalog,
    in_parallel,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


class Buyer(Customer):
    """A user in Pune who can also preview and place orders."""

    def try_preview(self) -> Response:
        return self._api.post("/api/orders/preview", headers=self._headers)

    def preview(self) -> dict:
        response = self.try_preview()
        assert response.status_code == 200, response.text
        return response.json()

    def confirmation(self) -> str:
        return self.preview()["confirmation_id"]

    def place(self, confirmation_id: object) -> Response:
        body = {"confirmation_id": confirmation_id}
        return self._api.post("/api/orders", json=body, headers=self._headers)


@pytest.fixture
def alice(api: TestClient) -> Buyer:
    """Her cart has two portions of rice and one of paneer, for 400 rupees."""
    buyer = Buyer(api)
    buyer.add("D9001", 2)
    buyer.add("D9002")
    return buyer


@pytest.fixture
def db(api: TestClient) -> Iterator[Session]:
    with Session(api.app.state.db_engine) as session:
        yield session


def count(db: Session, model: type) -> int:
    db.rollback()  # Start a new transaction, to see what others have committed.
    return db.scalar(select(func.count()).select_from(model))


def assert_nothing_ordered(db: Session, buyer: Buyer) -> None:
    assert (count(db, Order), count(db, OrderItem)) == (0, 0)
    assert buyer.cart()["items"]


def make_older(db: Session, confirmation_id: str, age: timedelta) -> None:
    """Move a confirmation into the past, which the triggers would normally prevent."""
    db.execute(text("SET LOCAL session_replication_role = replica"))
    db.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.id == uuid.UUID(confirmation_id))
        .values(
            created_at=OrderConfirmation.created_at - age,
            expires_at=OrderConfirmation.expires_at - age,
        )
    )
    db.commit()


# The normal flow


@pytest.mark.parametrize("path", ["", "/preview"])
def test_a_token_is_required(api: TestClient, path: str) -> None:
    assert api.post(f"/api/orders{path}").status_code == 401


def test_preview_shows_what_will_be_ordered(alice: Buyer, db: Session) -> None:
    cart_before = alice.cart()
    response = alice.try_preview()

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    uuid.UUID(body.pop("confirmation_id"))
    expires_at = datetime.fromisoformat(body.pop("expires_at"))
    assert timedelta(minutes=4) < expires_at - db.scalar(func.now()) <= timedelta(minutes=5)
    address = body["delivery"].pop("address")
    assert address
    assert body == {
        "step": 1,
        "total_steps": 1,
        "restaurant": {"id": "R901", "name": "Spice Corner"},
        "items": [
            {
                "dish_id": "D9001",
                "name": "Plain Rice",
                "unit_price": "100.00",
                "quantity": 2,
                "line_total": "200.00",
            },
            {
                "dish_id": "D9002",
                "name": "Chilli Paneer",
                "unit_price": "200.00",
                "quantity": 1,
                "line_total": "200.00",
            },
        ],
        "total": "400.00",
        "delivery": {"city": "Pune", "latitude": LATITUDE, "longitude": LONGITUDE},
        "eta_minutes": 20,  # The slower dish. The restaurant is at the same place.
    }
    assert INJECTION not in response.text
    assert count(db, Order) == 0
    assert alice.cart() == cart_before


def test_placing_an_order(alice: Buyer, db: Session) -> None:
    preview = alice.preview()
    version = alice.cart()["version"]
    response = alice.place(preview["confirmation_id"])

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["result"] == "placed"
    order = body["order"]
    assert order["status"] == "placed"
    for name in ("restaurant", "items", "total", "delivery", "eta_minutes"):
        assert order[name] == preview[name]

    saved = db.scalars(select(Order)).one()
    assert (str(saved.id), saved.user_id, saved.total_amount) == (
        order["id"],
        db.scalar(select(User.id)),
        400,
    )
    assert sum(item.unit_price * item.quantity for item in saved.items) == saved.total_amount
    assert db.get_one(OrderConfirmation, saved.confirmation_id).used_at is not None
    assert (alice.cart()["items"], alice.cart()["version"]) == ([], version + 1)


def test_confirmation_ids_are_random_and_unique(alice: Buyer) -> None:
    ids = {alice.confirmation() for _ in range(20)}
    assert len(ids) == 20
    assert {uuid.UUID(id).version for id in ids} == {4}


def test_order_does_not_change_with_the_menu_or_the_profile(
    api: TestClient, alice: Buyer
) -> None:
    confirmation_id = alice.confirmation()
    placed = alice.place(confirmation_id).json()

    change_catalog(api, update(Dish).values(price=999, name="Renamed", prep_minutes=90))
    change_catalog(api, update(Restaurant).values(name="Renamed"))
    alice.patch_profile(delivery_address="Somewhere else", city="Mumbai")

    assert alice.place(confirmation_id).json() == placed


# Confirmations that cannot be used


@pytest.mark.parametrize("body", [None, {}, {"confirmation_id": None}])
def test_missing_confirmation(alice: Buyer, db: Session, body: object) -> None:
    alice.preview()
    response = alice._api.post("/api/orders", json=body, headers=alice._headers)

    assert response.status_code == 422
    assert_nothing_ordered(db, alice)


@pytest.mark.parametrize("confirmation_id", ["", "yes", 1, True, "' OR 1=1 --", "\x00"])
def test_malformed_confirmation(alice: Buyer, db: Session, confirmation_id: object) -> None:
    assert alice.place(confirmation_id).status_code == 422
    assert_nothing_ordered(db, alice)


def test_clients_cannot_choose_the_total_or_the_user(alice: Buyer, db: Session) -> None:
    body = {"confirmation_id": alice.confirmation()}
    for extra in ({"total": "1.00"}, {"user_id": str(uuid.uuid4())}):
        response = alice._api.post("/api/orders", json=body | extra, headers=alice._headers)
        assert response.status_code == 422
    assert_nothing_ordered(db, alice)


def test_invented_confirmation(alice: Buyer, db: Session) -> None:
    alice.preview()
    assert_refused(alice.place(str(uuid.uuid4())), 404, "confirmation_not_found")
    assert_nothing_ordered(db, alice)


def test_another_users_confirmation(api: TestClient, alice: Buyer, db: Session) -> None:
    bob = Buyer(api)
    bob.add("D9001", 2)
    bob.add("D9002")  # The same cart and version as Alice's.
    confirmation_id = alice.confirmation()

    stolen = bob.place(confirmation_id)
    assert_refused(stolen, 404, "confirmation_not_found")
    assert stolen.json() == bob.place(str(uuid.uuid4())).json()  # Reveals nothing.
    assert_nothing_ordered(db, bob)

    assert alice.place(confirmation_id).status_code == 201
    assert_refused(bob.place(confirmation_id), 404, "confirmation_not_found")


def test_confirmation_expires_after_five_minutes(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    make_older(db, confirmation_id, timedelta(minutes=5))

    assert_refused(alice.place(confirmation_id), 409, "confirmation_expired")
    assert_nothing_ordered(db, alice)
    assert alice.place(alice.confirmation()).status_code == 201


def test_confirmation_works_until_it_expires(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    make_older(db, confirmation_id, timedelta(minutes=4, seconds=30))
    assert alice.place(confirmation_id).status_code == 201


# Changes after the preview


@pytest.mark.parametrize(
    "change",
    [
        lambda alice: alice.add("D9001"),
        lambda alice: alice.set("D9001", 1),
        lambda alice: alice.remove("D9001"),
        # Back to the same dishes, but the user has touched the cart since.
        lambda alice: (alice.add("D9001"), alice.set("D9001", 2)),
        lambda alice: (alice.clear(), alice.add("D9001", 2), alice.add("D9002")),
        lambda alice: alice.patch_profile(delivery_address="Somewhere else"),
        lambda alice: alice.patch_profile(latitude=LATITUDE + 0.01, longitude=LONGITUDE),
        lambda alice: alice.patch_profile(allergens=["peanut"]),
        lambda alice: alice.patch_profile(diet="veg"),
    ],
    ids=[
        "added", "updated", "removed", "restored", "rebuilt",
        "address", "coordinates", "allergens", "diet",
    ],
)  # fmt: skip
def test_user_changes_make_a_confirmation_stale(alice: Buyer, db: Session, change) -> None:
    confirmation_id = alice.confirmation()
    change(alice)

    assert_refused(alice.place(confirmation_id), 409, "confirmation_stale")
    assert_nothing_ordered(db, alice)
    assert alice.place(alice.confirmation()).status_code == 201


@pytest.mark.parametrize(
    "statement",
    [
        update(Dish).where(Dish.id == "D9001").values(price=Decimal("100.01")),
        update(Dish).where(Dish.id == "D9001").values(price=1),  # Even if it is cheaper.
        update(Dish).where(Dish.id == "D9001").values(name="Fried Rice"),
        update(Restaurant).where(Restaurant.id == "R901").values(name="New Owner"),
    ],
    ids=["dearer", "cheaper", "dish renamed", "restaurant renamed"],
)
def test_catalog_changes_make_a_confirmation_stale(
    api: TestClient, alice: Buyer, db: Session, statement: object
) -> None:
    confirmation_id = alice.confirmation()
    change_catalog(api, statement)

    assert_refused(alice.place(confirmation_id), 409, "confirmation_stale")
    assert_nothing_ordered(db, alice)


def test_swapped_prices_with_the_same_total_are_noticed(
    api: TestClient, alice: Buyer, db: Session
) -> None:
    confirmation_id = alice.confirmation()
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price=50))
    change_catalog(api, update(Dish).where(Dish.id == "D9002").values(price=300))

    assert alice.cart()["total"] == "400.00"
    assert_refused(alice.place(confirmation_id), 409, "confirmation_stale")
    assert_nothing_ordered(db, alice)


def test_unrelated_changes_do_not_matter(api: TestClient, alice: Buyer) -> None:
    confirmation_id = alice.confirmation()
    alice.patch_profile(budget=400)
    change_catalog(api, update(Dish).where(Dish.id == "D9003").values(price=1))
    assert alice.place(confirmation_id).status_code == 201


# Rules, which apply to the preview and again when placing


def close_restaurant(api: TestClient, alice: Buyer) -> None:
    change_catalog(api, update(Restaurant).where(Restaurant.id == "R901").values(is_open=False))


def move_restaurant(api: TestClient, alice: Buyer) -> None:
    change_catalog(api, update(Restaurant).where(Restaurant.id == "R901").values(lat=19.5))


def change_ingredients(api: TestClient, alice: Buyer) -> None:
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(allergens=["peanut"]))


BLOCKERS = {
    "closed": (close_restaurant, "restaurant_closed"),
    "too far": (move_restaurant, "not_deliverable"),
    "other city": (lambda api, alice: alice.patch_profile(city="Mumbai"), "not_deliverable"),
    "allergy": (lambda api, alice: alice.patch_profile(allergens=["dairy"]), "dish_not_allowed"),
    "diet": (lambda api, alice: alice.patch_profile(diet="jain"), "dish_not_allowed"),
    "budget": (lambda api, alice: alice.patch_profile(budget="399.99"), "over_budget"),
    "no diet": (lambda api, alice: alice.patch_profile(diet=None), "profile_incomplete"),
    "no allergens": (lambda api, alice: alice.patch_profile(allergens=None), "profile_incomplete"),
    "no address": (
        lambda api, alice: alice.patch_profile(delivery_address=None),
        "profile_incomplete",
    ),
    "no city": (lambda api, alice: alice.patch_profile(city=None), "profile_incomplete"),
    "no location": (
        lambda api, alice: alice.patch_profile(latitude=None, longitude=None),
        "profile_incomplete",
    ),
}


@pytest.mark.parametrize(("block", "code"), BLOCKERS.values(), ids=BLOCKERS)
def test_rules_apply_to_the_preview(
    api: TestClient, alice: Buyer, db: Session, block, code: str
) -> None:
    block(api, alice)
    assert_refused(alice.try_preview(), 409, code)
    assert count(db, OrderConfirmation) == 0


@pytest.mark.parametrize(("block", "code"), BLOCKERS.values(), ids=BLOCKERS)
def test_rules_apply_again_when_placing(
    api: TestClient, alice: Buyer, db: Session, block, code: str
) -> None:
    confirmation_id = alice.confirmation()
    block(api, alice)
    assert_refused(alice.place(confirmation_id), 409, code)
    assert_nothing_ordered(db, alice)


def test_dish_that_becomes_unsafe(api: TestClient, db: Session) -> None:
    buyer = Buyer(api, allergens=["peanut"])
    buyer.add("D9001")
    confirmation_id = buyer.confirmation()
    change_ingredients(api, buyer)

    assert_refused(buyer.place(confirmation_id), 409, "dish_not_allowed")
    assert_refused(buyer.try_preview(), 409, "dish_not_allowed")
    assert_nothing_ordered(db, buyer)


def test_empty_cart(api: TestClient, alice: Buyer) -> None:
    alice.clear()
    assert_refused(alice.try_preview(), 409, "cart_empty")
    assert_refused(Buyer(api).try_preview(), 409, "cart_empty")


def test_budget_equal_to_the_total_is_enough(alice: Buyer) -> None:
    alice.patch_profile(budget=400)
    assert alice.place(alice.confirmation()).status_code == 201


# Expensive orders


@pytest.fixture
def rich(api: TestClient) -> Buyer:
    """The cart costs 2,100 rupees, which needs two confirmations."""
    buyer = Buyer(api)
    buyer.add("D9006", 6)
    return buyer


def second_confirmation(response: Response) -> dict:
    assert response.status_code == 202, response.text
    assert response.json()["result"] == "second_confirmation_required"
    return response.json()["confirmation"]


def test_expensive_order_needs_two_confirmations(rich: Buyer, db: Session) -> None:
    first = rich.preview()
    assert (first["step"], first["total_steps"], first["total"]) == (1, 2, "2100.00")

    second = second_confirmation(rich.place(first["confirmation_id"]))
    assert (second["step"], second["total_steps"]) == (2, 2)
    assert second["confirmation_id"] != first["confirmation_id"]
    for name in ("restaurant", "items", "total", "delivery", "eta_minutes"):
        assert second[name] == first[name]
    assert_nothing_ordered(db, rich)

    response = rich.place(second["confirmation_id"])
    assert (response.status_code, response.json()["order"]["total"]) == (201, "2100.00")
    assert rich.cart()["items"] == []


def test_first_confirmation_never_places_an_expensive_order(rich: Buyer, db: Session) -> None:
    first = rich.confirmation()
    answers = [second_confirmation(rich.place(first)) for _ in range(4)]
    assert all(answer == answers[0] for answer in answers)
    assert count(db, OrderConfirmation) == 2
    assert_nothing_ordered(db, rich)


@pytest.mark.parametrize(("price", "steps"), [("2000.00", 1), ("2000.01", 2)])
def test_exactly_2000_needs_one_confirmation(
    api: TestClient, price: str, steps: int
) -> None:
    change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price=Decimal(price)))
    buyer = Buyer(api)
    buyer.add("D9001")
    preview = buyer.preview()

    assert preview["total_steps"] == steps
    expected = 201 if steps == 1 else 202
    assert buyer.place(preview["confirmation_id"]).status_code == expected


def test_second_confirmation_expires(rich: Buyer, db: Session) -> None:
    first = rich.confirmation()
    second = second_confirmation(rich.place(first))["confirmation_id"]
    make_older(db, second, timedelta(minutes=5))

    assert_refused(rich.place(second), 409, "confirmation_expired")
    assert_nothing_ordered(db, rich)


def test_changes_between_the_two_confirmations(api: TestClient, rich: Buyer, db: Session) -> None:
    second = second_confirmation(rich.place(rich.confirmation()))["confirmation_id"]
    rich.patch_profile(delivery_address="Somewhere else")
    assert_refused(rich.place(second), 409, "confirmation_stale")

    second = second_confirmation(rich.place(rich.confirmation()))["confirmation_id"]
    close_restaurant(api, rich)
    assert_refused(rich.place(second), 409, "restaurant_closed")
    assert_nothing_ordered(db, rich)


def test_another_users_second_confirmation(api: TestClient, rich: Buyer) -> None:
    second = second_confirmation(rich.place(rich.confirmation()))["confirmation_id"]
    bob = Buyer(api)
    bob.add("D9006", 6)
    assert_refused(bob.place(second), 404, "confirmation_not_found")


def test_budget_still_applies_to_expensive_orders(rich: Buyer, db: Session) -> None:
    second = second_confirmation(rich.place(rich.confirmation()))["confirmation_id"]
    rich.patch_profile(budget=2000)
    assert_refused(rich.place(second), 409, "over_budget")
    assert_nothing_ordered(db, rich)


# Retries and simultaneous requests


def test_retry_returns_the_same_order(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    placed = alice.place(confirmation_id)
    alice.add("D9003")  # A new cart, which a retry must not order or clear.

    retry = alice.place(confirmation_id)
    assert (placed.status_code, retry.status_code) == (201, 200)
    assert retry.json() == placed.json()
    assert count(db, Order) == 1
    assert alice.quantities() == {"D9003": 1}


def test_retry_works_after_the_confirmation_expires(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    placed = alice.place(confirmation_id)
    db.execute(text("SET LOCAL session_replication_role = replica"))
    past = timedelta(hours=1)
    db.execute(
        update(OrderConfirmation).values(
            created_at=OrderConfirmation.created_at - past,
            expires_at=OrderConfirmation.expires_at - past,
            used_at=OrderConfirmation.used_at - past,
        )
    )
    db.commit()
    assert alice.place(confirmation_id).json() == placed.json()


def test_retries_of_an_expensive_order(rich: Buyer, db: Session) -> None:
    first = rich.confirmation()
    second = second_confirmation(rich.place(first))["confirmation_id"]
    placed = rich.place(second)

    for confirmation_id in (first, second):
        retry = rich.place(confirmation_id)
        assert (retry.status_code, retry.json()) == (200, placed.json())
    assert count(db, Order) == 1


def test_two_previews_place_one_order(alice: Buyer, db: Session) -> None:
    first, second = alice.confirmation(), alice.confirmation()
    assert alice.place(second).status_code == 201
    assert_refused(alice.place(first), 409, "confirmation_stale")
    assert count(db, Order) == 1


def test_parallel_uses_of_one_confirmation(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    responses = in_parallel([lambda: alice.place(confirmation_id)] * 12)

    assert sorted(response.status_code for response in responses) == [200] * 11 + [201]
    assert len({response.json()["order"]["id"] for response in responses}) == 1
    assert count(db, Order) == 1


def test_parallel_uses_of_different_confirmations(alice: Buyer, db: Session) -> None:
    ids = [alice.confirmation() for _ in range(8)]
    responses = in_parallel([lambda id=id: alice.place(id) for id in ids])

    assert sorted(response.status_code for response in responses) == [201] + [409] * 7
    assert count(db, Order) == 1


def test_parallel_first_confirmations_give_one_second(rich: Buyer, db: Session) -> None:
    first = rich.confirmation()
    responses = in_parallel([lambda: rich.place(first)] * 8)

    assert len({second_confirmation(response)["confirmation_id"] for response in responses}) == 1
    assert_nothing_ordered(db, rich)


def test_ordering_while_the_cart_changes(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    placed, added = in_parallel(
        [lambda: alice.place(confirmation_id), lambda: alice.add("D9003")]
    )

    assert added.status_code == 200
    if placed.status_code == 201:  # The order came first, so the new dish is still there.
        assert alice.quantities() == {"D9003": 1}
    else:
        assert_refused(placed, 409, "confirmation_stale")
        assert alice.quantities() == {"D9001": 2, "D9002": 1, "D9003": 1}
        assert count(db, Order) == 0


@contextmanager
def placing_while_locked(db: Session, buyer: Buyer, confirmation_id: str) -> Iterator[list]:
    """Start placing an order that has to wait for db to commit, which happens at the end."""
    responses: list[Response] = []
    thread = threading.Thread(target=lambda: responses.append(buyer.place(confirmation_id)))
    thread.start()
    time.sleep(0.5)
    assert not responses, "The request did not wait"
    yield responses
    db.commit()
    thread.join(timeout=10)


def test_price_change_that_is_being_saved_is_noticed(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    db.execute(update(Dish).where(Dish.id == "D9001").values(price=1))
    with placing_while_locked(db, alice, confirmation_id) as responses:
        pass
    assert_refused(responses[0], 409, "confirmation_stale")
    assert_nothing_ordered(db, alice)


def test_confirmation_that_expires_while_waiting(alice: Buyer, db: Session) -> None:
    confirmation_id = alice.confirmation()
    make_older(db, confirmation_id, timedelta(minutes=4, seconds=59))
    db.execute(select(Cart).with_for_update())
    with placing_while_locked(db, alice, confirmation_id) as responses:
        time.sleep(1)
    assert_refused(responses[0], 409, "confirmation_expired")
    assert_nothing_ordered(db, alice)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE dishes SET price = 1 WHERE id = 'D9001'",
        "UPDATE restaurants SET is_open = false WHERE id = 'R901'",
        "UPDATE profiles SET allergens = '{dairy}'",
        "UPDATE cart_items SET quantity = 9; UPDATE carts SET version = version + 1",
    ],
)
def test_details_cannot_change_between_the_checks_and_the_commit(
    api: TestClient, alice: Buyer, db: Session, statement: str
) -> None:
    confirmation_id = uuid.UUID(alice.confirmation())
    user_id = db.scalar(select(User.id))
    db.rollback()
    with Session(api.app.state.db_engine) as placing:
        orders.place_order(placing, user_id, confirmation_id)
        db.execute(text("SET LOCAL lock_timeout = '200ms'"))
        with pytest.raises(OperationalError, match="lock timeout"):
            for part in statement.split(";"):
                db.execute(text(part))
        placing.commit()


def test_different_users_can_order_at_the_same_time(api: TestClient, db: Session) -> None:
    buyers = [Buyer(api) for _ in range(6)]
    for buyer in buyers:
        buyer.add("D9001")
    ids = [buyer.confirmation() for buyer in buyers]
    with ThreadPoolExecutor(len(buyers)) as pool:
        responses = list(pool.map(lambda pair: pair[0].place(pair[1]), zip(buyers, ids)))

    assert [response.status_code for response in responses] == [201] * 6
    assert count(db, Order) == 6


# Failures part of the way through


@pytest.mark.parametrize("step", ["_save_order", "clear_cart", "commit"])
def test_failure_leaves_everything_as_it_was(
    alice: Buyer, db: Session, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    confirmation_id = alice.confirmation()
    before = alice.cart()
    owner = {"_save_order": orders, "clear_cart": cart, "commit": Session}[step]
    original = getattr(owner, step)

    def fail(*args: object, **kwargs: object) -> None:
        if step != "commit":  # Do the work first, so that there is something to undo.
            original(*args, **kwargs)
        raise RuntimeError("Simulated failure")

    with monkeypatch.context() as patch:
        patch.setattr(owner, step, fail)
        with pytest.raises(RuntimeError, match="Simulated failure"):
            alice.place(confirmation_id)

    assert_nothing_ordered(db, alice)
    assert alice.cart() == before
    assert db.get_one(OrderConfirmation, uuid.UUID(confirmation_id)).used_at is None
    assert alice.place(confirmation_id).status_code == 201  # The user can simply try again.


def test_user_with_an_order_cannot_be_deleted(alice: Buyer, db: Session) -> None:
    alice.place(alice.confirmation())
    with pytest.raises(Exception, match="fk_orders_user_id_users"):
        db.execute(text("DELETE FROM users"))
    assert count(db, User) == 1
