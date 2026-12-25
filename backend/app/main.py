from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import (
    cart_error_response,
    hashing_busy_response,
    profile_incomplete_response,
    rate_limited_response,
    validation_error_response,
)
from app.api.router import api_router
from app.cart import CartError
from app.core.config import Settings, get_settings
from app.core.passwords import HashingBusyError
from app.core.rate_limit import RateLimitedError, RateLimiter
from app.db.health import DatabaseProbe
from app.db.session import create_db_engine
from app.safety import ProfileIncompleteError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    app.state.db_engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter()
    app.state.db_engine = create_db_engine(settings)
    app.state.database_probe = DatabaseProbe(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(RequestValidationError, validation_error_response)
    app.add_exception_handler(HashingBusyError, hashing_busy_response)
    app.add_exception_handler(RateLimitedError, rate_limited_response)
    app.add_exception_handler(CartError, cart_error_response)
    app.add_exception_handler(ProfileIncompleteError, profile_incomplete_response)
    app.include_router(api_router)
    return app


app = create_app()
