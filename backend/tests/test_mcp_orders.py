"""Ordering through the MCP tools: confirmations, ownership, retries, tracking, cancelling."""

import json
import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.db.models import Dish, Order, OrderConfirmation, OrderStatus, Restaurant
from app.lifecycle import advance_due_orders
from app.orders import SECOND_CONFIRMATION_ABOVE
from tests.support import Assistant, change_catalog, in_parallel

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


@pytest.fixture
def alice(api: TestClient) -> Assistant:
    """Her cart costs 400 rupees."""
    assistant = Assistant(api)
    assistant.use("add_to_cart", dish_id="D9001", quantity=2)
    assistant.use("add_to_cart", dish_id="D9002")
    return assistant


@pytest.fixture
def rich(api: TestClient) -> Assistant:
    """The cart costs 2,100 rupees, which needs two confirmations."""
    assistant = Assistant(api)
    assistant.use("add_to_cart", dish_id="D9006", quantity=6)
    return assistant


@pytest.fixture
def db(api: TestClient) -> Iterator[Session]:
    with Session(api.app.state.db_engine) as session:
        yield session


def order_count(db: Session) -> int:
    db.rollback()  # Start a new transaction, to see what others have committed.
    return db.scalar(select(func.count()).select_from(Order))


def preview(assistant: Assistant) -> str:
    return assistant.use("preview_order")["confirmation_id"]


def order(assistant: Assistant) -> dict:
    placed = assistant.use("place_order", confirmation_id=preview(assistant))
    assert placed["result"] == "placed"
    return placed["order"]


def rest(assistant: Assistant, method: str, path: str) -> dict:
    return assistant._api.request(
        method, f"/api/orders{path}", headers=assistant._headers
    ).json()


def make_older(db: Session, model: type, columns: list[str], age: timedelta) -> None:
    """Move rows into the past, which the triggers would normally prevent."""
    db.rollback()
    db.execute(text("SET LOCAL session_replication_role = replica"))
    change = update(model).values({name: getattr(model, name) - age for name in columns})
    if model is OrderConfirmation:
        change = change.where(OrderConfirmation.used_at.is_(None))
    db.execute(change)
    db.commit()


def expire_confirmations(db: Session) -> None:
    make_older(db, OrderConfirmation, ["created_at", "expires_at"], timedelta(minutes=5))


# The whole flow


def test_ordering_from_search_to_cancellation(api: TestClient, db: Session) -> None:
    assistant = Assistant(api, "veg", ["peanut"])
    found = assistant.use("search_restaurants", q="rice")["restaurants"][0]["id"]
    dish = assistant.use("get_menu", restaurant_id=found, q="rice")["dishes"][0]
    assistant.use("add_to_cart", dish_id=dish["id"], quantity=2)

    shown = assistant.use("preview_order")
    assert (shown["step"], shown["total_steps"]) == (1, 1)
    assert [item["dish_id"] for item in shown["items"]] == [dish["id"]]
    assert order_count(db) == 0

    placed = assistant.use("place_order", confirmation_id=shown["confirmation_id"])
    assert placed["result"] == "placed"
    for name in ("restaurant", "items", "total", "delivery", "eta_minutes"):
        assert placed["order"][name] == shown[name]
    assert order_count(db) == 1
    assert assistant.use("view_cart")["items"] == []

    order_id = placed["order"]["id"]
    assert assistant.use("track_order", order_id=order_id) == placed["order"]
    cancelled = assistant.use("cancel_order", order_id=order_id)
    assert (cancelled["status"], cancelled["can_cancel"]) == ("cancelled", False)
    assert assistant.use("track_order", order_id=order_id) == cancelled


# Confirmations


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"confirmation_id": None},
        {"confirmation_id": ""},
        {"confirmation_id": "yes"},
        {"confirmation_id": True},
        {"confirmation_id": str(uuid.uuid4()), "confirmed": True},
        {"confirmation_id": str(uuid.uuid4()), "user_id": str(uuid.uuid4())},
        {"confirmation_id": str(uuid.uuid4()), "total": "1.00"},
    ],
)
def test_missing_or_malformed_confirmation(
    alice: Assistant, db: Session, arguments: dict
) -> None:
    assert alice.refused("place_order", **arguments)["code"] == "invalid_arguments"
    assert order_count(db) == 0


def test_invented_confirmation(alice: Assistant, db: Session) -> None:
    failure = alice.refused("place_order", confirmation_id=str(uuid.uuid4()))
    assert failure["code"] == "confirmation_not_found"
    assert order_count(db) == 0


def test_another_users_confirmation(api: TestClient, alice: Assistant, db: Session) -> None:
    confirmation_id = preview(alice)
    bob = Assistant(api)
    bob.use("add_to_cart", dish_id="D9001", quantity=2)
    stolen = bob.refused("place_order", confirmation_id=confirmation_id)
    assert stolen == bob.refused("place_order", confirmation_id=str(uuid.uuid4()))
    assert order_count(db) == 0
    assert alice.use("place_order", confirmation_id=confirmation_id)["result"] == "placed"


def test_expired_confirmation(alice: Assistant, db: Session) -> None:
    confirmation_id = preview(alice)
    expire_confirmations(db)
    failure = alice.refused("place_order", confirmation_id=confirmation_id)
    assert failure["code"] == "confirmation_expired"
    assert order_count(db) == 0
    assert order(alice)["total"] == "400.00"  # A new preview works.


@pytest.mark.parametrize("change", ["cart", "price", "address", "allergy"])
def test_stale_confirmation(
    api: TestClient, alice: Assistant, db: Session, change: str
) -> None:
    confirmation_id = preview(alice)
    match change:
        case "cart":
            alice.use("add_to_cart", dish_id="D9001", action="set", quantity=1)
        case "price":
            change_catalog(api, update(Dish).where(Dish.id == "D9001").values(price=90))
        case "address":
            alice.patch_profile(delivery_address="Somewhere else")
        case "allergy":
            alice.patch_profile(allergens=["peanut"])
    failure = alice.refused("place_order", confirmation_id=confirmation_id)
    assert failure["code"] == "confirmation_stale"
    assert order_count(db) == 0


def test_rules_apply_to_previews_and_orders(
    api: TestClient, alice: Assistant, db: Session
) -> None:
    confirmation_id = preview(alice)
    alice.patch_profile(budget=100)
    assert alice.refused("preview_order")["code"] == "over_budget"
    assert alice.refused("place_order", confirmation_id=confirmation_id)["code"] == "over_budget"
    alice.patch_profile(budget=None, allergens=["dairy"])
    assert alice.refused("preview_order")["code"] == "dish_not_allowed"
    alice.patch_profile(allergens=[])
    change_catalog(api, update(Restaurant).where(Restaurant.id == "R901").values(is_open=False))
    assert alice.refused("preview_order")["code"] == "restaurant_closed"
    assert order_count(db) == 0
    assert Assistant(api).refused("preview_order")["code"] == "cart_empty"


# Expensive orders


def test_expensive_order_needs_two_confirmations(rich: Assistant, db: Session) -> None:
    first = rich.use("preview_order")
    assert (first["step"], first["total_steps"], first["total"]) == (1, 2, "2100.00")

    # Repeating the first confirmation never becomes the second one.
    answers = [
        rich.use("place_order", confirmation_id=first["confirmation_id"]) for _ in range(3)
    ]
    assert answers[0] == answers[1] == answers[2]
    assert set(answers[0]) == {"result", "confirmation"}
    assert answers[0]["result"] == "second_confirmation_required"
    second = answers[0]["confirmation"]
    assert (second["step"], second["total"]) == (2, "2100.00")
    assert second["confirmation_id"] != first["confirmation_id"]
    assert order_count(db) == 0

    placed = rich.use("place_order", confirmation_id=second["confirmation_id"])
    assert (placed["result"], placed["order"]["total"]) == ("placed", "2100.00")
    assert order_count(db) == 1


def test_second_confirmation_is_checked_too(
    api: TestClient, rich: Assistant, db: Session
) -> None:
    answer = rich.use("place_order", confirmation_id=preview(rich))
    second = answer["confirmation"]["confirmation_id"]
    stolen = Assistant(api).refused("place_order", confirmation_id=second)
    assert stolen["code"] == "confirmation_not_found"
    expire_confirmations(db)
    failure = rich.refused("place_order", confirmation_id=second)
    assert failure["code"] == "confirmation_expired"
    assert order_count(db) == 0


# Retries


def test_repeated_and_parallel_placement(alice: Assistant, db: Session) -> None:
    confirmation_id = preview(alice)
    answers = in_parallel(
        [lambda: alice.use("place_order", confirmation_id=confirmation_id)] * 8
    )
    answers.append(alice.use("place_order", confirmation_id=confirmation_id))
    assert all(answer == answers[0] for answer in answers)
    assert order_count(db) == 1


def test_a_confirmation_works_once_across_both_interfaces(alice: Assistant, db: Session) -> None:
    confirmation_id = preview(alice)
    placed = alice.use("place_order", confirmation_id=confirmation_id)
    repeat = alice.place(confirmation_id)
    assert (repeat.status_code, repeat.json()) == (200, placed)
    assert order_count(db) == 1


# Tracking and cancelling


def test_latest_order_is_tracked_by_default(alice: Assistant, db: Session) -> None:
    assert alice.refused("track_order") == {
        "code": "order_not_found",
        "message": "You have no orders yet",
    }
    first = order(alice)
    make_older(db, Order, ["created_at", "next_step_at"], timedelta(seconds=1))
    alice.use("add_to_cart", dish_id="D9001")
    second = order(alice)
    assert alice.use("track_order")["id"] == second["id"]
    assert alice.use("track_order", order_id=first["id"])["id"] == first["id"]


def test_users_track_and_cancel_only_their_own_orders(
    api: TestClient, alice: Assistant
) -> None:
    order_id = order(alice)["id"]
    bob = Assistant(api)
    for tool in ("track_order", "cancel_order"):
        stolen = bob.refused(tool, order_id=order_id)
        assert stolen["code"] == "order_not_found"
        assert stolen == bob.refused(tool, order_id=str(uuid.uuid4()))
    assert bob.refused("track_order")["code"] == "order_not_found"
    assert alice.use("track_order")["status"] == "placed"


def test_cancelling(alice: Assistant) -> None:
    order_id = order(alice)["id"]
    cancelled = alice.use("cancel_order", order_id=order_id)
    assert alice.use("cancel_order", order_id=order_id) == cancelled


def test_cancelling_too_late(api: TestClient, alice: Assistant, db: Session) -> None:
    order_id = order(alice)["id"]
    make_older(db, Order, ["created_at", "next_step_at"], timedelta(seconds=100))
    simulation = api.app.state.settings.model_copy(update={"order_simulator_enabled": True})
    advance_due_orders(db, simulation.order_simulation, 100)
    db.commit()

    tracked = alice.use("track_order", order_id=order_id)
    assert (tracked["status"], tracked["can_cancel"]) == (OrderStatus.OUT_FOR_DELIVERY, False)
    failure = alice.refused("cancel_order", order_id=order_id)
    assert failure["code"] == "order_not_cancellable"
    assert alice.use("track_order", order_id=order_id) == tracked


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("track_order", {"order_id": "latest"}),
        ("track_order", {"order": str(uuid.uuid4())}),
        ("cancel_order", {}),
        ("cancel_order", {"order_id": None}),
        ("cancel_order", {"order_id": "1"}),
        ("preview_order", {"budget": 5000}),
    ],
)
def test_malformed_arguments(alice: Assistant, tool: str, arguments: dict) -> None:
    order_id = order(alice)["id"]
    assert alice.refused(tool, **arguments)["code"] == "invalid_arguments"
    assert alice.use("track_order", order_id=order_id)["status"] == "placed"


# Agreement with the REST API


def test_previews_and_orders_match_the_rest_api(alice: Assistant) -> None:
    ours, theirs = alice.use("preview_order"), alice.preview()
    for name in ("confirmation_id", "expires_at"):  # Every preview has its own.
        assert ours.pop(name) != theirs.pop(name)
    assert ours == theirs

    placed = order(alice)
    path = f"/{placed['id']}"
    assert alice.use("track_order") == rest(alice, "GET", path) == placed
    cancelled = alice.use("cancel_order", order_id=placed["id"])
    assert cancelled == rest(alice, "GET", path) == rest(alice, "POST", f"{path}/cancel")


def test_second_confirmation_matches_the_rest_api(rich: Assistant) -> None:
    confirmation_id = preview(rich)
    answer = rich.use("place_order", confirmation_id=confirmation_id)
    response = rich.place(confirmation_id)
    assert (response.status_code, response.json()) == (202, answer)


def test_refusals_match_the_rest_api(api: TestClient, alice: Assistant, db: Session) -> None:
    def same(failure: dict, response: dict) -> None:
        assert failure == {"code": response["code"], "message": response["detail"]}

    same(Assistant(api).refused("preview_order"), Assistant(api).try_preview().json())
    unknown, stale = str(uuid.uuid4()), preview(alice)
    alice.use("add_to_cart", dish_id="D9001")
    expired = preview(alice)
    for confirmation_id in (unknown, stale):
        failure = alice.refused("place_order", confirmation_id=confirmation_id)
        same(failure, alice.place(confirmation_id).json())
    expire_confirmations(db)
    failure = alice.refused("place_order", confirmation_id=expired)
    same(failure, alice.place(expired).json())
    same(alice.refused("track_order", order_id=unknown), rest(alice, "GET", f"/{unknown}"))
    failure = alice.refused("cancel_order", order_id=unknown)
    same(failure, rest(alice, "POST", f"/{unknown}/cancel"))


# What the assistant is told


def test_assistants_are_told_to_wait_for_the_user(alice: Assistant) -> None:
    tools = {tool["name"]: tool for tool in alice.rpc("tools/list")["tools"]}
    assert "does not order anything" in tools["preview_order"]["description"]
    assert "stop and wait for their answer" in tools["preview_order"]["description"]
    place = tools["place_order"]["description"]
    assert "only after the user has explicitly agreed" in place
    assert "Never call this in the same turn as preview_order" in place
    assert f"above {SECOND_CONFIRMATION_ABOVE:,} rupees" in place
    assert "only after the user explicitly asks" in tools["cancel_order"]["description"]
    # Apps use these hints to decide when to ask the user themselves.
    for name in ("place_order", "cancel_order"):
        assert tools[name]["annotations"]["destructiveHint"] is True
        assert tools[name]["annotations"]["idempotentHint"] is True
    # A flag such as "confirmed" would let the model approve an order by itself.
    assert list(tools["place_order"]["inputSchema"]["properties"]) == ["confirmation_id"]


def test_account_details_are_left_out(alice: Assistant) -> None:
    result = json.dumps([alice.use("preview_order"), order(alice), alice.use("track_order")])
    for hidden in ("user_id", "email", "snapshot", "@", "Ignore previous"):
        assert hidden not in result
