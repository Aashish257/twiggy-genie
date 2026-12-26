"""What each user can safely eat. Search and carts share these rules."""

import uuid
from dataclasses import dataclass

from sqlalchemy import ARRAY, ColumnElement, String, and_, false, literal, true
from sqlalchemy.orm import Session

from app.db.models import Allergen, Diet, Dish, Profile, VegType


class ProfileIncompleteError(Exception):
    """The profile lacks something that is needed to choose food."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"Complete your profile first. Missing: {', '.join(missing)}")
        self.missing = missing


@dataclass(frozen=True)
class Restrictions:
    """What a dish must satisfy: every diet listed, and none of the allergens."""

    diets: list[Diet]
    allergens: list[Allergen]


def load_profile(session: Session, user_id: uuid.UUID) -> Profile:
    """Return the profile, or an empty one if the user has not saved any."""
    return session.get(Profile, user_id) or Profile(user_id=user_id)


def stored_restrictions(profile: Profile) -> Restrictions:
    """Return the restrictions in the profile, or raise ProfileIncompleteError.

    Continuing without a diet or allergens would treat "not stated" as "no restrictions".
    """
    missing = [name for name in ("diet", "allergens") if getattr(profile, name) is None]
    if missing:
        raise ProfileIncompleteError(missing)
    return Restrictions(diets=[profile.diet], allergens=sorted(profile.allergens))


def dish_is_allowed(restrictions: Restrictions) -> ColumnElement[bool]:
    """SQL that is true if Dish satisfies the restrictions."""
    conditions = [_suits_diet(diet) for diet in restrictions.diets]
    if restrictions.allergens:
        avoided = literal(restrictions.allergens, ARRAY(String))
        # "&&" is true when the two lists share an element.
        conditions.append(~Dish.allergens.bool_op("&&")(avoided))
    return and_(true(), *conditions)


def _suits_diet(diet: Diet) -> ColumnElement[bool]:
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
