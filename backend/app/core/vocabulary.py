"""Turns the words people use into the names used in the dataset.

Anything that is not recognised is rejected. Ignoring an unknown allergen would make the
user believe that they are protected from it.
"""

import re
from enum import StrEnum

from app.db.models import Allergen


class City(StrEnum):
    """The cities that have restaurants."""

    BENGALURU = "Bengaluru"
    CHENNAI = "Chennai"
    DELHI = "Delhi"
    HYDERABAD = "Hyderabad"
    MUMBAI = "Mumbai"
    PUNE = "Pune"


class Cuisine(StrEnum):
    BIRYANI = "Biryani"
    CHINESE = "Chinese"
    DESSERTS = "Desserts"
    HEALTHY = "Healthy"
    NORTH_INDIAN = "North Indian"
    SEAFOOD = "Seafood"
    SOUTH_INDIAN = "South Indian"
    STREET_FOOD = "Street Food"


# Singular and lowercase. Plurals ending in "s" are recognised automatically.
_ALLERGEN_WORDS = {
    Allergen.DAIRY: ["dairy", "milk", "lactose", "cheese", "paneer", "butter", "ghee", "curd"],
    Allergen.EGG: ["egg"],
    Allergen.GLUTEN: ["gluten", "wheat", "barley", "rye", "maida", "semolina"],
    Allergen.PEANUT: ["peanut", "groundnut", "ground nut"],
    Allergen.SHELLFISH: ["shellfish", "shrimp", "prawn", "crab", "lobster"],
    Allergen.SOY: ["soy", "soya", "soybean", "soya bean", "soy bean", "tofu"],
    Allergen.TREE_NUT: [
        "tree nut", "treenut", "almond", "cashew", "cashew nut", "walnut", "pistachio", "hazelnut",
    ],
}  # fmt: skip
_ALLERGENS = {word: allergen for allergen, words in _ALLERGEN_WORDS.items() for word in words}

_CITIES = {city.lower(): city for city in City} | {
    "bangalore": City.BENGALURU,
    "bombay": City.MUMBAI,
    "madras": City.CHENNAI,
    "new delhi": City.DELHI,
}
_CUISINES = {cuisine.lower(): cuisine for cuisine in Cuisine}


def _simplify(text: str) -> str:
    """Lowercase, and treat spaces, hyphens and underscores alike: "Tree-Nut" is "tree nut"."""
    return re.sub(r"[\s_-]+", " ", text).strip().lower()


def parse_allergen(text: str) -> Allergen:
    word = _simplify(text)
    singular = word.removesuffix("s")
    if singular == "nut":
        raise ValueError("'nuts' is ambiguous. Use peanut, tree_nut or both")
    allergen = _ALLERGENS.get(word) or _ALLERGENS.get(singular)
    if allergen is None:
        raise ValueError(f"Unsupported allergen. Supported: {', '.join(Allergen)}")
    return allergen


def parse_city(text: str) -> City:
    city = _CITIES.get(_simplify(text))
    if city is None:
        raise ValueError(f"Unsupported city. Supported: {', '.join(City)}")
    return city


def parse_cuisine(text: str) -> Cuisine:
    cuisine = _CUISINES.get(_simplify(text))
    if cuisine is None:
        raise ValueError(f"Unsupported cuisine. Supported: {', '.join(Cuisine)}")
    return cuisine
