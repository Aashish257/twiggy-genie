"""Values that endpoints can ask FastAPI for."""

import uuid
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.core.config import Settings
from app.core.rate_limit import RateLimiter
from app.core.tokens import InvalidTokenError, read_access_token
from app.db.models import User
from app.db.session import SessionDep

def _get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def _get_client_ip(request: Request) -> str:
    """Return the address to count attempts against."""
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One IPv6 customer usually controls a whole /64 network, so count it as one.
        return str(ip_network((address.packed, 64), strict=False))
    return host


SettingsDep = Annotated[Settings, Depends(_get_app_settings)]
RateLimiterDep = Annotated[RateLimiter, Depends(_get_rate_limiter)]
ClientIp = Annotated[str, Depends(_get_client_ip)]


def forbid_caching(response: Response) -> None:
    """Keep personal data, such as addresses and allergies, out of browser and proxy caches."""
    response.headers["Cache-Control"] = "no-store"


@dataclass(frozen=True)
class AuthenticatedUser:
    """The signed-in user, without the password hash, so that no endpoint can return it."""

    id: uuid.UUID
    email: str


# auto_error=False lets every failure below give the same response.
_bearer = HTTPBearer(auto_error=False)


def _get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: SessionDep,
    settings: SettingsDep,
) -> AuthenticatedUser:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        user_id = read_access_token(credentials.credentials, settings)
    except InvalidTokenError:
        raise unauthorized from None
    # The token stays valid after an account is deleted, so check on every request.
    user = session.execute(select(User.id, User.email).where(User.id == user_id)).one_or_none()
    if user is None:
        raise unauthorized
    return AuthenticatedUser(id=user.id, email=user.email)


CurrentUser = Annotated[AuthenticatedUser, Depends(_get_current_user)]
