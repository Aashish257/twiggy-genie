import uuid
from decimal import Decimal
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Response
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    model_validator,
)
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.core.vocabulary import parse_allergen, parse_city
from app.db.models import Allergen, Diet, Profile
from app.db.session import SessionDep


def _forbid_caching(response: Response) -> None:
    # Profiles contain home addresses and health information.
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/profile", tags=["profile"], dependencies=[Depends(_forbid_caching)])

# What ordering will need. Budget is optional.
_REQUIRED_TO_ORDER = (
    "diet",
    "allergens",
    "delivery_address",
    "city",
    "latitude",
    "longitude",
)


def _clean_address(address: str) -> str:
    """Put the address on one line, and check that PostgreSQL can store it."""
    address = " ".join(address.split())
    if "\x00" in address or any("\ud800" <= character <= "\udfff" for character in address):
        raise ValueError("Address contains invalid characters")
    if not 1 <= len(address) <= 300:
        raise ValueError("Address must have 1 to 300 characters")
    return address


def _sort_unique(allergens: list[Allergen]) -> list[Allergen]:
    return sorted(set(allergens))


class ProfileUpdate(BaseModel):
    """The fields to change. Omitted fields keep their value, and null clears one."""

    # Without this, a misspelled "allergens" would be ignored, and the user not protected.
    model_config = ConfigDict(extra="forbid")

    diet: Diet | None = None
    # An empty list means "no allergies". Null means "not stated".
    allergens: (
        Annotated[
            list[Annotated[str, AfterValidator(parse_allergen)]],
            Field(max_length=50),
            AfterValidator(_sort_unique),
        ]
        | None
    ) = None
    delivery_address: Annotated[str, AfterValidator(_clean_address)] | None = None
    city: Annotated[str, AfterValidator(parse_city)] | None = None
    # Limited to India, which catches swapped coordinates and an accidental 0, 0.
    latitude: Annotated[float, Field(ge=6, le=38)] | None = None
    longitude: Annotated[float, Field(ge=68, le=98)] | None = None
    budget: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)] | None = None

    @model_validator(mode="after")
    def _check_coordinates_together(self) -> Self:
        # Changing only one would combine half of the new location with half of the old.
        sent = {"latitude", "longitude"} & self.model_fields_set
        if len(sent) == 1 or (self.latitude is None) != (self.longitude is None):
            raise ValueError("Send latitude and longitude together")
        return self


class ProfileResponse(BaseModel):
    """A profile in which null means that the user has not said."""

    model_config = ConfigDict(from_attributes=True)

    diet: Diet | None = None
    allergens: list[Allergen] | None = None
    delivery_address: str | None = None
    city: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    budget: Decimal | None = None

    @computed_field
    @property
    def missing_fields(self) -> list[str]:
        """What the user must still fill in before they can order."""
        return [name for name in _REQUIRED_TO_ORDER if getattr(self, name) is None]


def _load_profile(session: Session, user_id: uuid.UUID) -> ProfileResponse:
    profile = session.get(Profile, user_id)
    return ProfileResponse.model_validate(profile) if profile else ProfileResponse()


@router.get("")
def get_profile(user: CurrentUser, session: SessionDep) -> ProfileResponse:
    return _load_profile(session, user.id)


@router.patch("")
def update_profile(body: ProfileUpdate, user: CurrentUser, session: SessionDep) -> ProfileResponse:
    changes = body.model_dump(exclude_unset=True)
    if changes:
        # One statement that names only the changed columns, so that simultaneous updates
        # cannot undo each other or both try to create the profile.
        session.execute(
            insert(Profile)
            .values(user_id=user.id, **changes)
            .on_conflict_do_update(
                index_elements=[Profile.user_id], set_=changes | {"updated_at": func.now()}
            )
        )
    profile = _load_profile(session, user.id)
    session.commit()
    return profile
