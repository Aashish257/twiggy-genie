"""Error responses shared by all endpoints."""

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.catalog import ProfileIncompleteError
from app.core.passwords import HashingBusyError
from app.core.rate_limit import RateLimitedError

async def validation_error_response(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    """Say which field is wrong and why, without the submitted values.

    FastAPI's default response includes them, which would expose passwords.
    """
    detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
    return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)


async def hashing_busy_response(request: Request, error: HashingBusyError) -> JSONResponse:
    return JSONResponse(
        {"detail": "The server is busy. Try again shortly."},
        status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Retry-After": "1"},
    )

async def rate_limited_response(request: Request, error: RateLimitedError) -> JSONResponse:
    return JSONResponse(
        {"detail": "Too many attempts. Try again later."},
        status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(error.retry_after)},
    )


async def profile_incomplete_response(
    request: Request, error: ProfileIncompleteError
) -> JSONResponse:
    return JSONResponse(
        {"detail": f"Complete your profile first. Missing: {', '.join(error.missing)}"},
        status.HTTP_409_CONFLICT,
    )
