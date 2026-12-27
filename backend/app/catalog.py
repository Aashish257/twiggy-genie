"""Restaurant and menu search, limited to what a user can safely eat.

The rules live here rather than in the HTTP routes, so that every caller gets them.
"""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ColumnElement, Row, Select, func, or_, select
from sqlalchemy.orm import Session

from app.api.fields import AllergenList, Budget, CityName, CuisineName
from app.core.vocabulary import City, Cuisine
from app.db.models import Diet, Dish, Profile, Restaurant
from app.delivery import distance_km, eta_minutes
from app.safety import (
    ProfileIncompleteError,
    Restrictions,
    dish_is_allowed,
    load_profile,
    stored_restrictions,
)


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

    q: Annotated[
        str,
        Field(max_length=100, description="Words that must all appear, such as 'paneer'"),
        AfterValidator(_check_text),
    ] = ""
    diet: Annotated[
        Diet | None, Field(description="An extra diet to respect besides the user's own")
    ] = None
    allergens: Annotated[
        AllergenList, Field(description="Extra allergens to avoid besides the user's own")
    ] = []
    max_price: Annotated[
        Budget | None, Field(description="Highest price of one dish, in rupees")
    ] = None
    min_rating: Annotated[
        Decimal | None, Field(ge=0, le=5, description="Lowest rating, from 0 to 5")
    ] = None
    min_spice: Annotated[
        Spice | None, Field(description="Lowest spice level. 4 or more is spicy")
    ] = None
    max_spice: Annotated[
        Spice | None, Field(description="Highest spice level. 2 or less is mild")
    ] = None
    max_eta_minutes: Annotated[
        int | None, Field(ge=1, le=600, description="Longest delivery time in minutes")
    ] = None
    sort: Annotated[
        Sort, Field(description="Highest rating, lowest price or fastest delivery first")
    ] = Sort.RATING
    limit: Annotated[int, Field(ge=1, le=50, description="How many results to return")] = 25
    offset: Annotated[
        int, Field(ge=0, le=10_000, description="How many results to skip, for the next page")
    ] = 0

    @model_validator(mode="after")
    def _check_spice_range(self) -> Self:
        if None not in (self.min_spice, self.max_spice) and self.min_spice > self.max_spice:
            raise ValueError("min_spice must not be greater than max_spice")
        return self


class RestaurantFilters(MenuFilters):
    """Filters for restaurants. min_rating applies to the restaurant, not to its dishes."""

    city: Annotated[
        CityName | None,
        Field(description=f"{', '.join(City)}. By default, the city in the user's profile"),
    ] = None
    cuisine: Annotated[CuisineName | None, Field(description=", ".join(Cuisine))] = None


class Reason(StrEnum):
    """Why a search found nothing."""

    NOT_OFFERED = "not_offered"  # No open restaurant there has it, whatever the filters are.
    # It exists, but this keeps it out. Several mean that each is enough, or all together.
    DIET = "diet"
    ALLERGENS = "allergens"
    PRICE = "price"
    RATING = "rating"
    SPICE = "spice"
    DELIVERY_TIME = "delivery_time"


@dataclass(frozen=True)
class Page:
    restrictions: Restrictions
    total: int
    rows: list[Row[Any]]
    budget: Decimal | None  # From the profile, for a whole order. It does not filter dishes.
    nothing_because: list["Reason"] = field(default_factory=list)  # Only for an empty search.


def _combine(profile: Profile, filters: MenuFilters) -> Restrictions:
    """Add the requested restrictions to the stored ones."""
    stored = stored_restrictions(profile)
    requested = [filters.diet] if filters.diet not in (None, profile.diet) else []
    return Restrictions(
        diets=[*stored.diets, *requested],
        allergens=sorted({*stored.allergens, *filters.allergens}),
    )


def _dish_conditions(
    profile: Profile, restrictions: Restrictions, filters: MenuFilters
) -> list[ColumnElement[bool]]:
    conditions = [dish_is_allowed(restrictions)]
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
    profile = load_profile(session, user_id)
    restrictions = _combine(profile, filters)
    city = filters.city or profile.city
    if city is None:
        raise ProfileIncompleteError(["city"])

    chosen = _choose_restaurants(city, filters)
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
        .where(*chosen, *_dish_conditions(profile, restrictions, filters))
        .group_by(Restaurant.id)
        # The ID settles ties, so that pages never repeat or skip a restaurant.
        .order_by(order, Restaurant.id)
    )
    rows = session.execute(statement.limit(filters.limit).offset(filters.offset)).all()
    total = _count(session, statement)
    reasons = [] if total else _explain_nothing(session, profile, restrictions, filters, city)
    return Page(restrictions, total, list(rows), profile.budget, reasons)


def _choose_restaurants(city: str, filters: RestaurantFilters) -> list[ColumnElement[bool]]:
    conditions = [Restaurant.is_open, Restaurant.city == city]
    if filters.cuisine is not None:
        conditions.append(Restaurant.cuisine == filters.cuisine)
    if filters.min_rating is not None:
        conditions.append(Restaurant.rating >= filters.min_rating)
    for word in filters.q.split():
        # Descriptions are not searched, because some contain injected instructions.
        columns = (Dish.name, Restaurant.name, Restaurant.cuisine)
        conditions.append(
            or_(*(column.icontains(word, autoescape=True) for column in columns))
        )
    return conditions


def _explain_nothing(
    session: Session,
    profile: Profile,
    restrictions: Restrictions,
    filters: RestaurantFilters,
    city: str,
) -> list[Reason]:
    """Search again without each limit. This returns no dishes, only which limit matters."""
    without = {
        Reason.DIET: (),
        Reason.ALLERGENS: (),
        Reason.PRICE: ("max_price",),
        Reason.RATING: ("min_rating",),
        Reason.SPICE: ("min_spice", "max_spice"),
        Reason.DELIVERY_TIME: ("max_eta_minutes",),
    }

    def exists(*reasons: Reason) -> bool:
        changes = {name: None for reason in reasons for name in without[reason]}
        weaker = filters.model_copy(update=changes)
        kept = Restrictions(
            diets=[] if Reason.DIET in reasons else restrictions.diets,
            allergens=[] if Reason.ALLERGENS in reasons else restrictions.allergens,
        )
        found = (
            select(Dish.id)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(*_choose_restaurants(city, weaker), *_dish_conditions(profile, kept, weaker))
            .limit(1)
        )
        return session.scalar(found) is not None

    if not exists(*without):
        return [Reason.NOT_OFFERED]
    active = [
        reason
        for reason, names in without.items()
        if any(getattr(filters, name) is not None for name in names)
        or (reason is Reason.DIET and set(restrictions.diets) != {Diet.NONVEG})
        or (reason is Reason.ALLERGENS and restrictions.allergens)
    ]
    return [reason for reason in active if exists(reason)] or active


def get_menu(
    session: Session, user_id: uuid.UUID, restaurant_id: str, filters: MenuFilters
) -> tuple[Row[Any], Page] | None:
    """Return a restaurant and its matching dishes, or None if it does not exist.

    A closed restaurant has no dishes to order.
    """
    profile = load_profile(session, user_id)
    restrictions = _combine(profile, filters)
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
    page = Page(restrictions, _count(session, statement), list(rows), profile.budget)
    return restaurant, page
