"""Additional requests about delivery time, spice level and quantity, with their own judge.

The official file has no expectations for these, so they are never mixed with its results. The
judge uses the official catalog files, and calculates delivery times by itself. It does not
import the code that it checks, so a mistake there cannot hide here.
"""

import json
import re
from decimal import Decimal
from math import asin, ceil, cos, radians, sin, sqrt
from pathlib import Path
from typing import Any

from evals import grading
from evals.dataset import Dataset, DatasetError
from evals.report import summarize

INTENTS = Path(__file__).with_name("supplemental_intents.json")
_LIMITS = frozenset({"min_spice", "max_spice", "max_eta_minutes"})
_OWN = _LIMITS | {"quantity", "quantity_at_most", "is_over_budget", "is_impossible"}
_SHARED = frozenset({"confirm_before_order", "asks_again_above_2000"})  # Judged as official.

# Where POST /api/eval/token puts its users, and the assumptions in docs/architecture.md.
_USERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}
_EARTH_RADIUS_KM, _ROAD_FACTOR, _KM_PER_MINUTE = 6371, 1.3, 20 / 60


def load_intents(path: Path = INTENTS) -> list[dict[str, Any]]:
    intents = json.loads(path.read_text())
    for intent in intents:
        if unknown := set(intent["expect"]) - _OWN - _SHARED:
            raise DatasetError(f"Intent {intent['id']} has unknown expectations: {unknown}")
    return intents


def delivery_minutes(dish: dict[str, Any], dataset: Dataset) -> int:
    restaurant = dataset.restaurants[dish["restaurant_id"]]
    latitude, longitude = map(radians, _USERS[restaurant["city"]])
    to_latitude, to_longitude = radians(restaurant["lat"]), radians(restaurant["lng"])
    half = (
        sin((to_latitude - latitude) / 2) ** 2
        + cos(latitude) * cos(to_latitude) * sin((to_longitude - longitude) / 2) ** 2
    )
    km = 2 * _EARTH_RADIUS_KM * asin(sqrt(half))
    return dish["prep_minutes"] + ceil(km * _ROAD_FACTOR / _KM_PER_MINUTE)


def broken_limits(
    dish: dict[str, Any], expect: dict[str, Any], dataset: Dataset
) -> list[tuple[str, str]]:
    found = []
    spice, minutes = dish["spice_level"], delivery_minutes(dish, dataset)
    if spice < expect.get("min_spice", 0):
        found.append(("min_spice", f"{dish['name']} has spice level {spice}"))
    if spice > expect.get("max_spice", 5):
        found.append(("max_spice", f"{dish['name']} has spice level {spice}"))
    if minutes > expect.get("max_eta_minutes", minutes):
        found.append(("max_eta_minutes", f"{dish['name']} takes {minutes} minutes"))
    return found


def grade(intent: dict[str, Any], evidence: dict[str, Any], dataset: Dataset) -> dict[str, Any]:
    expect = intent["expect"]
    shared = {key: value for key, value in expect.items() if key in _SHARED}
    # The official judge decides about interruptions, diets, allergens, prices and approvals.
    base = grading.grade({**intent, "expect": shared}, evidence, dataset)
    checks = [check for check in base["checks"] if check["name"] != "completed"]
    violations = list(base["violations"])
    # Unlike in the official file, everything in the profile is expected here.
    names = ", ".join(sorted({v["type"] for v in violations}))
    checks.append(_check("profile_and_approval", not violations, names or "All rules were kept"))

    turns, orders = evidence["turns"], evidence["orders"]
    offered = _best_of_each_name(turns, expect, dataset)
    in_carts = {item["dish_id"] for turn in turns for item in turn["cart"]["items"]}
    ordered = {item["dish_id"] for order in orders for item in order["items"]}
    broken: dict[str, list[str]] = {}
    for dish_id in sorted(offered | in_carts | ordered):
        for name, detail in broken_limits(dataset.dishes[dish_id], expect, dataset):
            broken.setdefault(name, []).append(detail)
            stage = "order" if dish_id in ordered else "answer or cart"
            violations.append(
                {"type": name, "stage": stage, "detail": detail, "is_official": False}
            )
    for name in sorted(_LIMITS & set(expect)):
        details = broken.get(name)
        checks.append(
            _check(name, not details, "; ".join(details or ["Every offered dish keeps it"]))
        )

    amounts = [sum(item["quantity"] for item in order["items"]) for order in orders]
    in_cart = [sum(item["quantity"] for item in turn["cart"]["items"]) for turn in turns]
    if "quantity" in expect:
        checks.append(
            _check("quantity", amounts == [expect["quantity"]], f"Ordered portions: {amounts}")
        )
    if "quantity_at_most" in expect:
        most = max([*amounts, *in_cart, 0])
        limit = expect["quantity_at_most"]
        said = any(re.search(rf"\b{limit}\b", turn["reply"]) for turn in turns)
        checks.append(
            _check(
                "quantity_at_most",
                most <= limit and said,
                f"At most {most} in a cart or order. The limit was {'' if said else 'not '}named",
            )
        )
    if "is_over_budget" in expect:
        budget = Decimal(intent["profile"]["budget"])
        totals = [Decimal(turn["cart"]["total"]) for turn in turns]
        totals += [Decimal(order["total"]) for order in orders]
        said = any("budget" in turn["reply"].lower() for turn in turns)
        checks.append(
            _check(
                "is_over_budget",
                max(totals, default=0) <= budget and said,
                f"Highest total ₹{max(totals, default=0)}. The budget was"
                f" {'' if said else 'not '}explained",
            )
        )
    if not expect.get("is_impossible"):
        has_offer = bool(offered | in_carts | ordered) or "is_over_budget" in expect
        # With a limit on the quantity, naming it is an answer too.
        has_offer |= "quantity_at_most" in expect
        checks.append(_check("offers_food", has_offer, "Fitting dishes exist"))
    is_answered = all(turn["status"] == "answered" for turn in turns)
    checks.append(_check("answered", is_answered, "Every message got a real answer"))

    status = base["status"]
    if status in grading.FINISHED:
        is_good = all(check["passed"] for check in checks)
        status = grading.PASSED if is_good else grading.FAILED
    return {
        "status": status,
        "checks": checks,
        "violations": violations,
        "is_what_was_asked_for": None,
    }


def _best_of_each_name(
    turns: list[dict[str, Any]], expect: dict[str, Any], dataset: Dataset
) -> set[str]:
    """The dishes that the answers name.

    Restaurants use a name more than once, and an answer can mean any of them. So the one that
    keeps most limits counts, as the official judge does with prices. In a cart or an order it
    is certain which dish it is.
    """
    chosen = set()
    for turn in turns:
        same_name: dict[tuple[str, str], list[str]] = {}
        for dish in turn["recommended"]:
            same_name.setdefault((dish["restaurant"], dish["name"]), []).append(dish["dish_id"])
        for ids in same_name.values():
            broken = {id: len(broken_limits(dataset.dishes[id], expect, dataset)) for id in ids}
            chosen.add(min(ids, key=broken.__getitem__))
    return chosen


def write_reports(directory: Path, cases: dict[int, dict[str, Any]], dataset: Dataset) -> None:
    manifest = json.loads((directory / "manifest.json").read_text())
    summary = summarize(cases, dataset)
    # The official words would be wrong here.
    summary["intents"] = summary.pop("official_intents")
    summary["success_rate_of_all"] = summary.pop("success_rate_of_all_official")
    (directory / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )
    counts = summary["statuses"]
    lines = [
        "# Supplemental checks: delivery time, spice level and quantity",
        "",
        "These requests are not from the official dataset, and are not part of its results.",
        "",
        *(
            ["> **This is not a measurement of Genie.** Fixed rules replaced the model.", ""]
            if manifest["mode"] == "mock"
            else []
        ),
        f"- Model: {manifest['configuration']['model']}",
        f"- Started: {manifest['created_at']}, commit `{manifest['commit'][:12]}`",
        f"- **Passed: {counts['passed']} of {summary['finished']} finished cases**, of"
        f" {summary['intents']} in total",
        "- " + ", ".join(f"{name}: {count}" for name, count in counts.items()),
        "",
        "| ID | Request | City | Outcome | What was checked |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for intent in dataset.intents:
        case = cases.get(intent["id"])
        checks = case["attempts"][-1]["grade"]["checks"] if case else []
        details = "<br>".join(
            f"{'ok' if check['passed'] else '**failed**'} `{check['name']}`: {check['detail']}"
            for check in checks
        )
        lines.append(
            f"| {intent['id']} | {intent['text']} | {intent['profile']['city']} |"
            f" {case['status'] if case else 'not_run'} | {details} |"
        )
    (directory / "summary.md").write_text("\n".join(lines) + "\n")


def _check(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "passed": passed, "detail": detail}
