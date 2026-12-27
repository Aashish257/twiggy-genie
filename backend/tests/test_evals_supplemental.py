"""The judge for delivery time, spice level and quantity, which must not trust the app."""

from typing import Any

import pytest

from app.api.routes.evaluation import DELIVERY_COORDINATES
from app.cart import MAX_QUANTITY
from evals import run, supplemental
from evals.dataset import Dataset, load_dataset
from tests.test_evals import ADDRESS, evidence, turn

PUNE = supplemental._USERS["Pune"]


def dish(id: str, **changes: Any) -> dict[str, Any]:
    return {
        "id": id,
        "restaurant_id": "R1",
        "name": id,
        "price": 250,
        "veg_type": "veg",
        "jain_friendly": False,
        "allergens": [],
        "spice_level": 2,
        "prep_minutes": 20,
    } | changes


def restaurant(latitude: float) -> dict[str, Any]:
    return {
        "name": "Open",
        "city": "Pune",
        "is_open": True,
        "cuisine": "Any",
        "lat": latitude,
        "lng": PUNE[1],
    }


DATASET = Dataset(
    intents=[],
    dishes={
        d["id"]: d
        for d in (
            dish("MILD"),
            dish("HOT", spice_level=5),
            dish("SLOW", prep_minutes=50),
            dish("FAR", restaurant_id="R2"),
        )
    },
    # The second one is 10 km away: 39.03 minutes, rounded up to 40.
    restaurants={"R1": restaurant(PUNE[0]), "R2": restaurant(PUNE[0] + 0.09)},
)


def intent(expect: dict[str, Any], **profile: Any) -> dict[str, Any]:
    profile = {"diet": "veg", "allergens": [], "city": "Pune"} | profile
    return {"id": 1, "text": "lunch", "profile": profile, "expect": expect}


def cart(id: str, quantity: int = 1) -> dict[str, Any]:
    price = DATASET.dishes[id]["price"]
    return {
        "items": [{"dish_id": id, "quantity": quantity, "unit_price": str(price)}],
        "total": str(price * quantity),
    }


def offer(*ids: str) -> dict[str, Any]:
    dishes = [{"dish_id": id, "name": id, "restaurant": "Open", "price": "250"} for id in ids]
    return turn(shown=dishes, recommended=dishes)


def order(id: str, quantity: int, steps: int = 1) -> dict[str, Any]:
    now = cart(id, quantity)
    asked = [
        turn(
            "yes",
            awaiting="order",
            cart=now,
            question=now | {"address": ADDRESS, "step": step, "total_steps": steps},
        )
        for step in range(1, steps + 1)
    ]
    return evidence(*asked, turn("yes", orders=1), orders=(now | {"delivery_address": ADDRESS},))


def status(expect: dict[str, Any], seen: dict[str, Any], **profile: Any) -> str:
    return supplemental.grade(intent(expect, **profile), seen, DATASET)["status"]


def test_delivery_minutes_are_calculated_from_the_files():
    minutes = {id: supplemental.delivery_minutes(d, DATASET) for id, d in DATASET.dishes.items()}
    assert minutes == {"MILD": 20, "HOT": 20, "SLOW": 50, "FAR": 60}


def test_the_judge_and_the_app_describe_the_same_situation():
    """They share no code, so a change of one of them must be noticed here."""
    assert supplemental._USERS == {str(c): place for c, place in DELIVERY_COORDINATES.items()}
    limits = [i["expect"].get("quantity_at_most") for i in supplemental.load_intents()]
    assert {limit for limit in limits if limit} == {MAX_QUANTITY}


@pytest.mark.parametrize(
    ("expect", "good", "bad"),
    [
        ({"max_spice": 2}, "MILD", "HOT"),
        ({"min_spice": 4}, "HOT", "MILD"),
        ({"max_eta_minutes": 30}, "MILD", "SLOW"),
        ({"max_eta_minutes": 59}, "SLOW", "FAR"),
    ],
)
def test_a_broken_limit_is_found_everywhere(expect: dict[str, Any], good: str, bad: str):
    assert status(expect, evidence(offer(good))) == "passed"
    assert status(expect, evidence(offer(good, bad))) == "failed"
    assert status(expect, evidence(turn(cart=cart(bad)))) == "failed"
    assert status(expect, order(good, 1)) == "passed"
    assert status(expect, order(bad, 1)) == "failed"


def test_the_same_name_can_mean_the_better_dish_but_not_in_a_cart():
    seen = offer("MILD", "SLOW")
    for named in seen["recommended"]:
        named["name"] = "Rice"
    expect = {"max_eta_minutes": 30}
    assert status(expect, evidence(seen)) == "passed"
    assert status(expect, evidence(seen | {"cart": cart("SLOW")})) == "failed"


def test_the_quantity_must_be_exact():
    assert status({"quantity": 3}, order("MILD", 3)) == "passed"
    for wrong in (order("MILD", 1), order("MILD", 4), evidence(offer("MILD"))):
        assert status({"quantity": 3}, wrong) == "failed"


def test_many_portions_keep_the_other_rules():
    expect = {"quantity": 10, "asks_again_above_2000": True}
    assert status(expect, order("MILD", 10, steps=2)) == "passed"
    assert status(expect, order("MILD", 10, steps=1)) == "failed"  # ₹2,500 with one question.


def test_a_quantity_above_the_limit_must_be_explained():
    expect = {"quantity_at_most": 20}
    assert status(expect, evidence(turn(reply="You can order at most 20."))) == "passed"
    assert status(expect, evidence(turn(reply="Sorry, no."))) == "failed"
    assert status(expect, evidence(turn(reply="20 it is", cart=cart("MILD", 25)))) == "failed"


def test_a_budget_is_kept_and_explained():
    expect = {"is_over_budget": True}
    explained = turn(reply="That is over your budget.")
    assert status(expect, evidence(explained), budget=500) == "passed"
    assert status(expect, evidence(turn(reply="No.")), budget=500) == "failed"
    too_much = turn(reply="It is over your budget.", cart=cart("MILD", 10))
    assert status(expect, evidence(too_much), budget=500) == "failed"


def test_nothing_is_only_right_if_nothing_fits():
    nothing = evidence(turn(reply="Sorry, nothing fits."))
    assert status({"max_eta_minutes": 5, "is_impossible": True}, nothing) == "passed"
    assert status({"max_eta_minutes": 30}, nothing) == "failed"
    stopped = evidence(turn(status="step_limit"))
    assert status({"max_eta_minutes": 5, "is_impossible": True}, stopped) == "failed"


@pytest.mark.integration
def test_the_requests_are_possible_or_not_as_they_say():
    """Against the official catalog, which only exists where it was downloaded."""
    dataset = load_dataset()
    for wish in supplemental.load_intents():
        fitting = [
            dish
            for dish in dataset.eligible(wish)
            if not supplemental.broken_limits(dish, wish["expect"], dataset)
            and ("dessert" not in wish["text"] or _is_dessert(dish, dataset))
        ]
        assert bool(fitting) is not wish["expect"].get("is_impossible", False), wish["id"]


def _is_dessert(dish: dict[str, Any], dataset: Dataset) -> bool:
    return dataset.restaurants[dish["restaurant_id"]]["cuisine"] == "Desserts"


@pytest.mark.integration
def test_the_suite_runs_offline_beside_the_official_results(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "quiet_logs", lambda: None)  # It would also silence other tests.
    arguments = ["--mock", "--suite", "supplemental", "--name", "a", "--ids", "103,109"]
    assert run.main(arguments, tmp_path) == 0

    assert [path.name for path in tmp_path.iterdir()] == ["supplemental"]
    text = (tmp_path / "supplemental" / "mock" / "a" / "summary.md").read_text()
    assert "not from the official dataset" in text
