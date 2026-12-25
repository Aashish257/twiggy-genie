"""Tokens for automated evaluations, each belonging to a fresh user."""

import uuid

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from app.api.dependencies import ClientIp, RateLimiterDep, SettingsDep
from app.api.fields import AllergenList, Budget, CityName
from app.core.rate_limit import Limit
from app.core.tokens import create_access_token
from app.core.vocabulary import City
from app.db.models import Diet, Profile, User
from app.db.session import SessionDep

router = APIRouter(prefix="/eval", tags=["evaluation"])

# Allowed in 15 minutes. All 40 sample intents can run 15 times, from one address.
TOKENS_PER_IP = 600

# ".invalid" is reserved, so nobody can own such an address. Signup and login reject it.
EMAIL_DOMAIN = "eval.invalid"

# The contract has no address, but delivery times need one. Every evaluation user in a city
# gets the same point in its centre, so that results can be repeated.
DELIVERY_COORDINATES = {
    City.BENGALURU: (12.9716, 77.5946),
    City.CHENNAI: (13.0827, 80.2707),
    City.DELHI: (28.6139, 77.2090),
    City.HYDERABAD: (17.3850, 78.4867),
    City.MUMBAI: (19.0760, 72.8777),
    City.PUNE: (18.5204, 73.8567),
}


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet
    # Required, so that a forgotten list is never taken to mean "no allergies".
    allergens: AllergenList
    city: CityName
    budget: Budget | None = None


class EvalTokenResponse(BaseModel):
    token: str


@router.post("/token")
def create_eval_token(
    body: EvalTokenRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> EvalTokenResponse:
    limiter.take(Limit(("eval-token-ip", client_ip), TOKENS_PER_IP))

    user_id = uuid.uuid4()
    latitude, longitude = DELIVERY_COORDINATES[body.city]
    # No password hash, so there is no password to log in with.
    session.add(User(id=user_id, email=f"{user_id}@{EMAIL_DOMAIN}"))
    session.flush()  # The profile refers to the user, so the user must be inserted first.
    session.add(
        Profile(
            user_id=user_id,
            delivery_address=f"Evaluation address, {body.city}",
            latitude=latitude,
            longitude=longitude,
            **body.model_dump(),
        )
    )
    token = create_access_token(user_id, settings)
    # Saves the user and the profile together. Any earlier error leaves neither.
    session.commit()

    response.headers["Cache-Control"] = "no-store"
    return EvalTokenResponse(token=token)
