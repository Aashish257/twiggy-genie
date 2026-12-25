import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app import orders
from app.api.dependencies import CurrentUser, forbid_caching
from app.db.models import OrderStatus
from app.db.session import SessionDep

router = APIRouter(
    prefix="/orders",
    tags=["orders"],
    dependencies=[Depends(forbid_caching)],
    responses={status.HTTP_409_CONFLICT: {"description": "Refused. See code for the reason"}},
)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: uuid.UUID


class _FromService(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RestaurantResponse(_FromService):
    id: str
    name: str


class ItemResponse(_FromService):
    dish_id: str
    name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class DeliveryResponse(_FromService):
    address: str
    city: str
    latitude: float
    longitude: float


class _Details(_FromService):
    restaurant: RestaurantResponse
    items: list[ItemResponse]
    total: Decimal
    delivery: DeliveryResponse
    eta_minutes: int


class ConfirmationResponse(_Details):
    """What the user must approve. Nothing is ordered until the last step is confirmed."""

    confirmation_id: uuid.UUID
    expires_at: datetime
    step: int
    total_steps: int


class OrderResponse(_Details):
    id: uuid.UUID
    status: OrderStatus
    placed_at: datetime


class PlacedResponse(BaseModel):
    result: Literal["placed"] = "placed"
    order: OrderResponse


class SecondConfirmationResponse(BaseModel):
    """Not ordered yet: ask the user again, and then send the new confirmation_id."""

    result: Literal["second_confirmation_required"] = "second_confirmation_required"
    confirmation: ConfirmationResponse


@router.post("/preview", response_model=ConfirmationResponse)
def preview_order(user: CurrentUser, session: SessionDep) -> orders.ConfirmationView:
    confirmation = orders.preview_order(session, user.id)
    session.commit()
    return confirmation


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_200_OK: {
            "model": PlacedResponse,
            "description": "This confirmation had already placed the order",
        },
        status.HTTP_202_ACCEPTED: {
            "model": SecondConfirmationResponse,
            "description": "Not ordered yet. A second confirmation is required",
        },
        status.HTTP_404_NOT_FOUND: {"description": "Confirmation not found"},
    },
)
def place_order(
    body: PlaceOrderRequest, response: Response, user: CurrentUser, session: SessionDep
) -> Annotated[PlacedResponse | SecondConfirmationResponse, Field(discriminator="result")]:
    placement = orders.place_order(session, user.id, body.confirmation_id)
    session.commit()
    if placement.order is None:
        response.status_code = status.HTTP_202_ACCEPTED
        return SecondConfirmationResponse(
            confirmation=ConfirmationResponse.model_validate(placement.confirmation)
        )
    if placement.is_repeat:
        response.status_code = status.HTTP_200_OK
    return PlacedResponse(order=OrderResponse.model_validate(placement.order))
