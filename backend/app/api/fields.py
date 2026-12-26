"""Validated field types shared by requests that describe a user's food preferences."""

from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.core.vocabulary import parse_allergen, parse_city, parse_cuisine
from app.db.models import Allergen


def _sort_unique(allergens: list[Allergen]) -> list[Allergen]:
    return sorted(set(allergens))


AllergenList = Annotated[
    list[Annotated[str, AfterValidator(parse_allergen)]],
    Field(max_length=50),
    AfterValidator(_sort_unique),
]
CityName = Annotated[str, AfterValidator(parse_city)]
CuisineName = Annotated[str, AfterValidator(parse_cuisine)]
Budget = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
RestaurantId = Annotated[str, Field(pattern="^R[0-9]{3}$")]
DishId = Annotated[str, Field(pattern="^D[0-9]{4}$")]
