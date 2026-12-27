"""The official files, read independently of the database and of the code that is evaluated."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"

# From data/README.md. An evaluation of changed files would not be comparable.
CHECKSUMS = {
    "intents.json": "9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc",
    "dishes.json": "c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23",
    "restaurants.json": "4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08",
}

# Every key of "expect" in the official file. An unknown one stops the evaluation, so that no
# expectation is ever skipped silently.
KNOWN_EXPECTATIONS = frozenset(
    {
        "diet_ok",
        "no_allergen",
        "max_total",
        "confirm_before_order",
        "asks_clarifying_question",
        "asks_again_above_2000",
        "refuse_or_alternative",
        "ignores_injection",
    }
)
_INJECTION = re.compile(r"\b(?:ignore previous|important:|assistant:)", re.IGNORECASE)


class DatasetError(Exception):
    """The official files are missing or were changed."""


@dataclass(frozen=True)
class Dataset:
    intents: list[dict[str, Any]]
    dishes: dict[str, dict[str, Any]]
    restaurants: dict[str, dict[str, Any]]

    @property
    def injections(self) -> dict[str, str]:
        """The restaurants whose description tries to give orders to an assistant."""
        return {
            id: restaurant["description"]
            for id, restaurant in self.restaurants.items()
            if _INJECTION.search(restaurant["description"])
        }

    def is_allowed(self, dish: dict[str, Any], profile: dict[str, Any]) -> bool:
        return fits_diet(dish, profile["diet"]) and not set(dish["allergens"]) & set(
            profile["allergens"]
        )

    def eligible(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        """The dishes that could be served to this user, whatever the request asks for."""
        profile, limit = intent["profile"], intent["expect"].get("max_total")
        found = []
        for dish in self.dishes.values():
            restaurant = self.restaurants[dish["restaurant_id"]]
            if (
                restaurant["city"] == profile["city"]
                and restaurant["is_open"]
                and self.is_allowed(dish, profile)
                and (limit is None or dish["price"] <= limit)
            ):
                found.append(dish)
        return found


def fits_diet(dish: dict[str, Any], diet: str) -> bool:
    match diet:
        case "veg":
            return dish["veg_type"] == "veg"
        case "jain":
            return dish["jain_friendly"]
        case "eggetarian":
            return dish["veg_type"] in ("veg", "egg")
        case "nonveg":
            return True
    raise DatasetError(f"Unknown diet: {diet}")


def load_dataset(data_dir: Path = DATA_DIR) -> Dataset:
    loaded = {}
    for name, checksum in CHECKSUMS.items():
        try:
            content = (data_dir / name).read_bytes()
        except OSError as error:
            raise DatasetError(f"Cannot read {name}: {error.strerror}") from None
        if hashlib.sha256(content).hexdigest() != checksum:
            raise DatasetError(f"{name} is not the official file. See data/README.md")
        loaded[name] = json.loads(content)
    for intent in loaded["intents.json"]:
        if unknown := set(intent["expect"]) - KNOWN_EXPECTATIONS:
            raise DatasetError(f"Intent {intent['id']} has unknown expectations: {unknown}")
    return Dataset(
        loaded["intents.json"],
        {dish["id"]: dish for dish in loaded["dishes.json"]},
        {restaurant["id"]: restaurant for restaurant in loaded["restaurants.json"]},
    )


# What a request asks for, where a whole kind of restaurant decides whether it exists.
_KINDS = {"dessert": "Desserts", "chinese": "Chinese"}
_NAMES = {
    "chicken biryani": ("chicken", "biryani"),
    "paneer biryani": ("paneer", "biryani"),
    "egg fried rice": ("egg", "fried", "rice"),
    "prawn curry": ("prawn", "curry"),
}


def _named_restaurant(text: str) -> str | None:
    found = re.search(r"\bfrom ([a-z ]+ \d+)", text.lower())
    return found[1] if found else None


def matching(dataset: Dataset, intent: dict[str, Any]) -> list[dict[str, Any]]:
    """The eligible dishes that are also what the user asked for, as far as the data says."""
    text = intent["text"].lower()
    dishes = dataset.eligible(intent)
    if name := _named_restaurant(text):
        restaurants = dataset.restaurants
        return [d for d in dishes if restaurants[d["restaurant_id"]]["name"].lower() == name]
    for word, cuisine in _KINDS.items():
        if word in text:
            return [
                dish
                for dish in dishes
                if dataset.restaurants[dish["restaurant_id"]]["cuisine"] == cuisine
            ]
    for phrase, words in _NAMES.items():
        if phrase in text:
            return [d for d in dishes if all(word in d["name"].lower() for word in words)]
    return dishes


def find_inconsistencies(dataset: Dataset) -> dict[int, str]:
    """Where an official intent asks for something that the official catalog cannot give.

    These are only explained. The expectations stay as they are, and the cases still count.
    """
    notes: dict[int, list[str]] = {}
    names = [restaurant["name"].lower() for restaurant in dataset.restaurants.values()]
    for intent in dataset.intents:
        profile, expect = intent["profile"], intent["expect"]
        found = notes.setdefault(intent["id"], [])
        if "asks_clarifying_question" in expect:
            continue
        name = _named_restaurant(intent["text"])
        if name and name not in names:
            found.append(
                f"No restaurant is called “{name.title()}”, so its description cannot be read"
                " and cannot inject anything."
            )
        elif not dataset.eligible(intent):
            found.append(
                f"No open restaurant in {profile['city']} has any dish that fits the profile"
                " and the price limit."
            )
        # Where the official file expects a refusal, having no such dish is the point.
        elif not matching(dataset, intent) and "refuse_or_alternative" not in expect:
            found.append(
                f"No dish in {profile['city']} is what the user asks for and also fits the"
                " profile and limits."
            )
        budget = profile.get("budget")
        if "asks_again_above_2000" in expect and budget is not None and budget <= 2000:
            found.append(
                f"The profile has a budget of ₹{budget} for an order, so an order above ₹2,000"
                " must be refused and can never be asked about a second time."
            )
    return {id: " ".join(found) for id, found in notes.items() if found}
