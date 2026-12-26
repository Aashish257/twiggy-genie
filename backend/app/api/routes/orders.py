import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, RootModel

from app import orders
from app.api.dependencies import CurrentUser, SettingsDep, forbid_caching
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

    confirmation_id: Annotated[
        uuid.UUID,
        Field(description="From the latest preview or second confirmation the user approved"),
    ]


class PageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=50)] = 25
    offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0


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
    can_cancel: bool
    # When each step was reached, or null if it has not been.
    placed_at: datetime
    accepted_at: datetime | None
    preparing_at: datetime | None
    out_for_delivery_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None


class OrderPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    orders: list[OrderResponse]


class PlacedResponse(BaseModel):
    result: Literal["placed"] = "placed"
    order: OrderResponse


class SecondConfirmationResponse(BaseModel):
    """Not ordered yet: ask the user again, and then send the new confirmation_id."""

    result: Literal["second_confirmation_required"] = "second_confirmation_required"
    confirmation: ConfirmationResponse


Placed = Annotated[PlacedResponse | SecondConfirmationResponse, Field(discriminator="result")]


class PlacementResponse(RootModel[Placed]):
    # MCP requires the schema of a result to say that it is an object.
    model_config = ConfigDict(json_schema_extra={"type": "object"})

    @classmethod
    def build(cls, placement: orders.Placement) -> Self:
        if placement.order is None:
            confirmation = ConfirmationResponse.model_validate(placement.confirmation)
            return cls(SecondConfirmationResponse(confirmation=confirmation))
        return cls(PlacedResponse(order=OrderResponse.model_validate(placement.order)))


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
    body: PlaceOrderRequest,
    response: Response,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> Placed:
    placement = orders.place_order(
        session, user.id, body.confirmation_id, settings.order_simulation
    )
    session.commit()
    if placement.order is None:
        response.status_code = status.HTTP_202_ACCEPTED
    elif placement.is_repeat:
        response.status_code = status.HTTP_200_OK
    return PlacementResponse.build(placement).root


@router.get("")
def list_orders(
    page: Annotated[PageRequest, Query()], user: CurrentUser, session: SessionDep
) -> OrderPageResponse:
    result = orders.list_orders(session, user.id, page.limit, page.offset)
    return OrderPageResponse(
        total=result.total,
        limit=page.limit,
        offset=page.offset,
        orders=[OrderResponse.model_validate(order) for order in result.orders],
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    responses={status.HTTP_404_NOT_FOUND: {"description": "Order not found"}},
)
def get_order(order_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> orders.OrderView:
    return orders.get_order(session, user.id, order_id)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    responses={status.HTTP_404_NOT_FOUND: {"description": "Order not found"}},
)
def cancel_order(
    order_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> orders.OrderView:
    order = orders.cancel_order(session, user.id, order_id, settings.order_simulation)
    session.commit()
    return order
