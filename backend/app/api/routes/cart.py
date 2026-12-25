from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from pydantic import BaseModel, ConfigDict, Field

from app import cart
from app.api.dependencies import CurrentUser, forbid_caching
from app.cart import MAX_QUANTITY, CartView
from app.db.session import SessionDep
from app.refusals import Code

router = APIRouter(
    prefix="/cart",
    tags=["cart"],
    dependencies=[Depends(forbid_caching)],
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Dish does not exist or is not in the cart"},
        status.HTTP_409_CONFLICT: {"description": "Change refused. See code for the reason"},
    },
)

_DISH_ID = "^D[0-9]{4}$"
DishId = Annotated[str, Path(pattern=_DISH_ID)]
# Strict, because true and "2" would otherwise be accepted as numbers.
Quantity = Annotated[int, Field(strict=True, ge=1, le=MAX_QUANTITY)]


class AddItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: Annotated[str, Field(pattern=_DISH_ID)]
    quantity: Quantity = 1


class UpdateItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Quantity


class _FromService(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RestaurantResponse(_FromService):
    id: str
    name: str
    is_open: bool


class ItemResponse(_FromService):
    dish_id: str
    name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class ProblemResponse(_FromService):
    code: Code
    message: str
    dish_id: str | None


class CartResponse(_FromService):
    """The cart at current prices. It must not be ordered while it has problems."""

    version: int
    restaurant: RestaurantResponse | None
    items: list[ItemResponse]
    total: Decimal
    budget: Decimal | None
    problems: list[ProblemResponse]


@router.get("", response_model=CartResponse)
def get_cart(user: CurrentUser, session: SessionDep) -> CartView:
    return cart.get_cart(session, user.id)


@router.delete("", response_model=CartResponse)
def clear_cart(user: CurrentUser, session: SessionDep) -> CartView:
    result = cart.clear_cart(session, user.id)
    session.commit()
    return result


@router.post("/items", response_model=CartResponse)
def add_item(body: AddItemRequest, user: CurrentUser, session: SessionDep) -> CartView:
    result = cart.add_item(session, user.id, body.dish_id, body.quantity)
    session.commit()
    return result


@router.patch("/items/{dish_id}", response_model=CartResponse)
def update_item(
    dish_id: DishId, body: UpdateItemRequest, user: CurrentUser, session: SessionDep
) -> CartView:
    result = cart.update_item(session, user.id, dish_id, body.quantity)
    session.commit()
    return result


@router.delete("/items/{dish_id}", response_model=CartResponse)
def remove_item(dish_id: DishId, user: CurrentUser, session: SessionDep) -> CartView:
    result = cart.remove_item(session, user.id, dish_id)
    session.commit()
    return result
