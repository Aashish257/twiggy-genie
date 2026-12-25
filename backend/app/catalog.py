"""Restaurant and menu search, limited to what a user can safely eat.

The rules live here rather than in the HTTP routes, so that every caller gets them.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Row,
    Select,
    String,
    false,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.orm import Session

from app.api.fields import AllergenList, Budget, CityName, CuisineName
from app.db.models import Allergen, Diet, Dish, Profile, Restaurant, VegType
from app.delivery import distance_km, eta_minutes


class ProfileIncompleteError(Exception):
    """The profile lacks something that a search needs."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__("Profile incomplete")
        self.missing = missing


class Sort(StrEnum):
    RATING = "rating"  # Highest first.
    PRICE = "price"  # Lowest first.
    ETA = "eta"  # Fastest first, and unknown last.


def _check_text(text: str) -> str:
    if "\x00" in text:
        raise ValueError("Search text contains invalid characters")
    return text


Spice = Annotated[int, Field(ge=0, le=5)]


class MenuFilters(BaseModel):
    """Filters for dishes. They can narrow the stored restrictions, but never relax them."""

    # A misspelled "allergens" must fail instead of being ignored.
    model_config = ConfigDict(extra="forbid")

    q: Annotated[str, Field(max_length=100), AfterValidator(_check_text)] = ""
    diet: Diet | None = None
    allergens: AllergenList = []
    max_price: Budget | None = None
    min_rating: Annotated[Decimal, Field(ge=0, le=5)] | None = None
    min_spice: Spice | None = None
    max_spice: Spice | None = None
    max_eta_minutes: Annotated[int, Field(ge=1, le=600)] | None = None
    sort: Sort = Sort.RATING
    limit: Annotated[int, Field(ge=1, le=50)] = 25
    offset: Annotated[int, Field(ge=0, le=10_000)] = 0

    @model_validator(mode="after")
    def _check_spice_range(self) -> Self:
        if None not in (self.min_spice, self.max_spice) and self.min_spice > self.max_spice:
            raise ValueError("min_spice must not be greater than max_spice")
        return self


class RestaurantFilters(MenuFilters):
    """Filters for restaurants. min_rating applies to the restaurant, not to its dishes."""

    city: CityName | None = None  # The profile's city by default.
    cuisine: CuisineName | None = None


@dataclass(frozen=True)
class Restrictions:
    """What a dish must satisfy: every diet listed, and none of the allergens."""

    diets: list[Diet]
    allergens: list[Allergen]


@dataclass(frozen=True)
class Page:
    restrictions: Restrictions
    total: int
    rows: list[Row[Any]]


def _load_profile(session: Session, user_id: uuid.UUID) -> Profile:
    """Return the profile, if it says what the user can eat.

    Searching without a diet or allergens would treat "not stated" as "no restrictions".
    """
    profile = session.get(Profile, user_id) or Profile(user_id=user_id)
    missing = [name for name in ("diet", "allergens") if getattr(profile, name) is None]
    if missing:
        raise ProfileIncompleteError(missing)
    return profile


def _combine(profile: Profile, filters: MenuFilters) -> Restrictions:
    """Add the requested restrictions to the stored ones."""
    requested = [filters.diet] if filters.diet not in (None, profile.diet) else []
    return Restrictions(
        diets=[profile.diet, *requested],
        allergens=sorted({*profile.allergens, *filters.allergens}),
    )


def _allowed_by(diet: Diet) -> ColumnElement[bool]:
    match diet:
        case Diet.VEG:
            return Dish.veg_type == VegType.VEG
        case Diet.JAIN:
            return Dish.jain_friendly
        case Diet.EGGETARIAN:
            return Dish.veg_type.in_([VegType.VEG, VegType.EGG])
        case Diet.NONVEG:
            return true()
        case _:
            return false()


def _dish_conditions(
    profile: Profile, restrictions: Restrictions, filters: MenuFilters
) -> list[ColumnElement[bool]]:
    conditions = [_allowed_by(diet) for diet in restrictions.diets]
    if restrictions.allergens:
        avoided = literal(restrictions.allergens, ARRAY(String))
        # "&&" is true when the two lists share an element.
        conditions.append(~Dish.allergens.bool_op("&&")(avoided))
    if filters.max_price is not None:
        conditions.append(Dish.price <= filters.max_price)
    if filters.min_spice is not None:
        conditions.append(Dish.spice_level >= filters.min_spice)
    if filters.max_spice is not None:
        conditions.append(Dish.spice_level <= filters.max_spice)
    if filters.max_eta_minutes is not None:
        # An unknown ETA is NULL, which never passes.
        conditions.append(eta_minutes(profile) <= filters.max_eta_minutes)
    return conditions


def _count(session: Session, statement: Select[Any]) -> int:
    return session.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))


def search_restaurants(session: Session, user_id: uuid.UUID, filters: RestaurantFilters) -> Page:
    """Find open restaurants with at least one dish that passes every filter by itself."""
    profile = _load_profile(session, user_id)
    city = filters.city or profile.city
    if city is None:
        raise ProfileIncompleteError(["city"])
    restrictions = _combine(profile, filters)

    lowest_price = func.min(Dish.price)
    fastest_eta = func.min(eta_minutes(profile))
    order = {
        Sort.RATING: Restaurant.rating.desc(),
        Sort.PRICE: lowest_price.asc(),
        Sort.ETA: fastest_eta.asc().nulls_last(),
    }[filters.sort]
    statement = (
        select(
            Restaurant.id,
            Restaurant.name,
            Restaurant.city,
            Restaurant.cuisine,
            Restaurant.rating,
            Restaurant.price_band,
            Restaurant.open_hours,
            distance_km(profile).label("distance_km"),
            func.count().label("matching_dishes"),
            lowest_price.label("lowest_price"),
            fastest_eta.label("fastest_eta_minutes"),
        )
        .join(Dish, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open, Restaurant.city == city)
        .where(*_dish_conditions(profile, restrictions, filters))
        .group_by(Restaurant.id)
        # The ID settles ties, so that pages never repeat or skip a restaurant.
        .order_by(order, Restaurant.id)
    )
    if filters.cuisine is not None:
        statement = statement.where(Restaurant.cuisine == filters.cuisine)
    if filters.min_rating is not None:
        statement = statement.where(Restaurant.rating >= filters.min_rating)
    for word in filters.q.split():
        # Descriptions are not searched, because some contain injected instructions.
        columns = (Dish.name, Restaurant.name, Restaurant.cuisine)
        statement = statement.where(
            or_(*(column.icontains(word, autoescape=True) for column in columns))
        )
    rows = session.execute(statement.limit(filters.limit).offset(filters.offset)).all()
    return Page(restrictions, _count(session, statement), list(rows))


def get_menu(
    session: Session, user_id: uuid.UUID, restaurant_id: str, filters: MenuFilters
) -> tuple[Row[Any], Page] | None:
    """Return a restaurant and its matching dishes, or None if it does not exist.

    A closed restaurant has no dishes to order.
    """
    profile = _load_profile(session, user_id)
    restaurant = session.execute(
        select(
            Restaurant.id,
            Restaurant.name,
            Restaurant.city,
            Restaurant.cuisine,
            Restaurant.rating,
            Restaurant.price_band,
            Restaurant.open_hours,
            Restaurant.is_open,
            distance_km(profile).label("distance_km"),
        ).where(Restaurant.id == restaurant_id)
    ).one_or_none()
    if restaurant is None:
        return None
    restrictions = _combine(profile, filters)

    eta = eta_minutes(profile)
    order = {
        Sort.RATING: Dish.rating.desc(),
        Sort.PRICE: Dish.price.asc(),
        Sort.ETA: eta.asc().nulls_last(),
    }[filters.sort]
    statement = (
        select(
            Dish.id,
            Dish.name,
            Dish.veg_type,
            Dish.jain_friendly,
            Dish.spice_level,
            Dish.allergens,
            Dish.price,
            Dish.prep_minutes,
            Dish.rating,
            eta.label("eta_minutes"),
        )
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Restaurant.id == restaurant_id, Restaurant.is_open)
        .where(*_dish_conditions(profile, restrictions, filters))
        .order_by(order, Dish.id)
    )
    if filters.min_rating is not None:
        statement = statement.where(Dish.rating >= filters.min_rating)
    for word in filters.q.split():
        statement = statement.where(Dish.name.icontains(word, autoescape=True))
    rows = session.execute(statement.limit(filters.limit).offset(filters.offset)).all()
    return restaurant, Page(restrictions, _count(session, statement), list(rows))
