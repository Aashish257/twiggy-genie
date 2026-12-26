"""Values that endpoints can ask FastAPI for."""

from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.authentication import AuthenticatedUser, authenticate
from app.core.config import Settings
from app.core.rate_limit import RateLimiter
from app.db.session import SessionDep

def _get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def get_client_ip(request: Request) -> str:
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
ClientIp = Annotated[str, Depends(get_client_ip)]


def forbid_caching(response: Response) -> None:
    """Keep personal data, such as addresses and allergies, out of browser and proxy caches."""
    response.headers["Cache-Control"] = "no-store"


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
    user = authenticate(session, credentials.credentials, settings)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[AuthenticatedUser, Depends(_get_current_user)]


def _get_access_token(
    _: CurrentUser,  # Checks the token first.
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
) -> str:
    return credentials.credentials


# The signed-in user's own token, for calling the MCP server as that user.
AccessToken = Annotated[str, Depends(_get_access_token)]
