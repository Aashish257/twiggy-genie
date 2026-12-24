import secrets
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import AfterValidator, BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import ClientIp, RateLimiterDep, SettingsDep
from app.core.config import Settings
from app.core.passwords import hash_password, verify_password
from app.core.rate_limit import Limit
from app.core.tokens import create_access_token
from app.db.models import User
from app.db.session import SessionDep

router = APIRouter(prefix="/auth", tags=["auth"])

# Attempts allowed in 15 minutes.
SIGNUPS_PER_IP = 10
FAILED_LOGINS_PER_IP_AND_EMAIL = 5
FAILED_LOGINS_PER_IP = 20
# High, because a low limit would let anyone lock a user out of their account.
FAILED_LOGINS_PER_EMAIL = 50

# Checked when there is no real hash, so that the response takes just as long.
_DUMMY_HASH = hash_password(SecretStr(secrets.token_urlsafe()))

def _check_encodable(password: SecretStr) -> SecretStr:
    """Reject broken Unicode, which JSON can carry but which cannot be hashed."""
    try:
        password.get_secret_value().encode()
    except UnicodeEncodeError:
        raise ValueError("Password contains invalid characters") from None
    return password


# Lowercase, so that each account has one spelling. EmailStr already trims spaces.
Email = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[SecretStr, Field(max_length=128), AfterValidator(_check_encodable)]


class SignupRequest(BaseModel):
    email: Email
    password: Annotated[Password, Field(min_length=12)]


class LoginRequest(BaseModel):
    email: Email
    # No minimum, so raising the signup minimum later cannot lock out existing users.
    password: Password

class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


def _token_response(user_id: uuid.UUID, settings: Settings, response: Response) -> TokenResponse:
    # Stops browsers and proxies from keeping a copy of the token.
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=create_access_token(user_id, settings),
        expires_in=settings.jwt_expiry_minutes * 60,
    )


@router.post(
    "/signup",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"description": "Email already registered"}},
)
def signup(
    body: SignupRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> TokenResponse:
    limiter.take(Limit(("signup-ip", client_ip), SIGNUPS_PER_IP))
    # Hashed first, because the session takes a database connection only when it is used.
    user = User(email=body.email, password_hash=hash_password(body.password))
    session.add(user)
    try:
        # No check beforehand: only the unique index can decide between two signups that
        # arrive together.
        session.flush()
    except IntegrityError as error:
        if error.orig.diag.constraint_name != "uq_users_email_lower":
            raise
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An account with this email already exists"
        ) from None
    token = _token_response(user.id, settings, response)
    session.commit()
    return token

@router.post(
    "/login",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Incorrect email or password"}},
)
def login(
    body: LoginRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> TokenResponse:
    limits = (
        Limit(("login-ip-email", client_ip, body.email), FAILED_LOGINS_PER_IP_AND_EMAIL),
        Limit(("login-ip", client_ip), FAILED_LOGINS_PER_IP),
        Limit(("login-email", body.email), FAILED_LOGINS_PER_EMAIL),
    )
    # Counted before checking, so that parallel guesses cannot slip past the limit.
    limiter.take(*limits)
    try:
        user = session.execute(
            select(User.id, User.password_hash).where(func.lower(User.email) == body.email)
        ).one_or_none()
        # Returns the database connection, so that it is not held while hashing.
        session.close()
        password_hash = user.password_hash if user else None
        is_correct = verify_password(body.password, password_hash or _DUMMY_HASH)
    except Exception:
        # The server failed, not the user, so do not count this against them.
        limiter.give_back(*limits)
        raise
    if user is None or password_hash is None or not is_correct:
        # The same answer for every cause, so it does not reveal who has an account.
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    limiter.give_back(*limits)
    return _token_response(user.id, settings, response)
