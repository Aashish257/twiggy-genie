from fastapi import APIRouter

from app.api.routes import auth, cart, chat, evaluation, health, orders, profile, restaurants

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(cart.router)
api_router.include_router(chat.router)
api_router.include_router(evaluation.router)
api_router.include_router(health.router)
api_router.include_router(orders.router)
api_router.include_router(profile.router)
api_router.include_router(restaurants.router)
