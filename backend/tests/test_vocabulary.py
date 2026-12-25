import pytest

from app.core.vocabulary import City, Cuisine, parse_allergen, parse_city, parse_cuisine
from app.db.models import Allergen


@pytest.mark.parametrize("allergen", list(Allergen))
def test_dataset_allergens_are_accepted_unchanged(allergen: Allergen) -> None:
    assert parse_allergen(allergen.value) is allergen


@pytest.mark.parametrize(
    ("text", "allergen"),
    [
        ("peanuts", Allergen.PEANUT),
        (" PEANUTS ", Allergen.PEANUT),
        ("groundnuts", Allergen.PEANUT),
        ("Ground Nut", Allergen.PEANUT),
        ("milk", Allergen.DAIRY),
        ("eggs", Allergen.EGG),
        ("Wheat", Allergen.GLUTEN),
        ("prawns", Allergen.SHELLFISH),
        ("soya", Allergen.SOY),
        ("tree nuts", Allergen.TREE_NUT),
        ("Tree-Nut", Allergen.TREE_NUT),
        ("cashews", Allergen.TREE_NUT),
    ],
)
def test_everyday_words_are_recognised(text: str, allergen: Allergen) -> None:
    assert parse_allergen(text) is allergen


@pytest.mark.parametrize("text", ["sesame", "mustard", "fish", "", "s", "peanut oil", "none"])
def test_unsupported_allergens_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="Unsupported allergen"):
        parse_allergen(text)


@pytest.mark.parametrize("text", ["nut", "Nuts"])
def test_nuts_must_be_clarified(text: str) -> None:
    with pytest.raises(ValueError, match="peanut, tree_nut or both"):
        parse_allergen(text)


@pytest.mark.parametrize(
    ("text", "city"),
    [
        *((city.value, city) for city in City),
        (" bengaluru ", City.BENGALURU),
        ("Bangalore", City.BENGALURU),
        ("Bombay", City.MUMBAI),
        ("Madras", City.CHENNAI),
        ("New Delhi", City.DELHI),
    ],
)
def test_cities_are_recognised(text: str, city: City) -> None:
    assert parse_city(text) is city


@pytest.mark.parametrize("text", ["", "Kolkata", "Bengalur"])
def test_cities_without_restaurants_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="Unsupported city"):
        parse_city(text)


@pytest.mark.parametrize("cuisine", list(Cuisine))
def test_cuisines_are_recognised_in_any_case(cuisine: Cuisine) -> None:
    assert parse_cuisine(f" {cuisine.upper()} ") is cuisine


def test_unknown_cuisines_are_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported cuisine"):
        parse_cuisine("Italian")
