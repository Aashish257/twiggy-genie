"""Placing, listing and cancelling orders. An order exists only once it is confirmed.

    preview_order  -> a confirmation that is valid for five minutes
    place_order    -> the order, or for an expensive order a second confirmation

    list_orders, get_order, cancel_order  -> the user's own orders

Callers commit. Placing an order saves it, uses up the confirmation and clears the cart in
the same transaction, so either all of it happens or none.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import cart, lifecycle
from app.db.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    Profile,
    Restaurant,
)
from app.delivery import eta_minutes
from app.lifecycle import Simulation
from app.refusals import Code, RefusedError
from app.safety import ProfileIncompleteError, load_profile

CONFIRMATION_LIFETIME = timedelta(minutes=5)
# Orders above this amount, in rupees, must be confirmed twice.
SECOND_CONFIRMATION_ABOVE = Decimal(2000)

# The parts of a snapshot, as described to the user when one has changed.
_SNAPSHOT_PARTS = {
    "restaurant": "the restaurant",
    "items": "the dishes or their prices",
    "delivery": "the delivery address",
    "restrictions": "your diet or allergies",
}


@dataclass(frozen=True)
class OrderRestaurant:
    id: str
    name: str


@dataclass(frozen=True)
class OrderLine:
    dish_id: str
    name: str
    unit_price: Decimal
    quantity: int

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Delivery:
    address: str
    city: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class ConfirmationView:
    """What the user is asked to approve."""

    confirmation_id: uuid.UUID
    expires_at: datetime
    step: int
    total_steps: int
    restaurant: OrderRestaurant
    items: list[OrderLine]
    total: Decimal
    delivery: Delivery
    eta_minutes: int


@dataclass(frozen=True)
class OrderView:
    id: uuid.UUID
    status: OrderStatus
    can_cancel: bool
    placed_at: datetime
    accepted_at: datetime | None
    preparing_at: datetime | None
    out_for_delivery_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    restaurant: OrderRestaurant
    items: list[OrderLine]
    total: Decimal
    delivery: Delivery
    eta_minutes: int


@dataclass(frozen=True)
class OrderPage:
    orders: list[OrderView]
    total: int


@dataclass(frozen=True)
class Placement:
    """Either the order, or the second confirmation that is needed before there is one."""

    order: OrderView | None = None
    confirmation: ConfirmationView | None = None
    is_repeat: bool = False  # The same request had already succeeded.


@dataclass(frozen=True)
class _Draft:
    cart_version: int
    total: Decimal
    eta_minutes: int
    # Everything the user approves. Money is text, because JSON numbers are not exact.
    snapshot: dict[str, Any]


def preview_order(session: Session, user_id: uuid.UUID) -> ConfirmationView:
    """Check the cart, and return a confirmation for ordering exactly what is in it now."""
    draft = _draft_order(session, user_id)
    return _view_confirmation(_save_confirmation(session, user_id, draft))


def place_order(
    session: Session, user_id: uuid.UUID, confirmation_id: uuid.UUID, simulation: Simulation
) -> Placement:
    """Use a confirmation. Repeating the call returns the first result again."""
    # Locking the cart makes simultaneous attempts by the same user wait for each other.
    current_cart = cart.lock_cart(session, user_id)
    confirmation = session.scalars(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user_id
        )
    ).one_or_none()
    if confirmation is None:
        # The same answer for another user's confirmation, so that it reveals nothing.
        raise RefusedError(Code.CONFIRMATION_NOT_FOUND, "There is no such confirmation")
    if confirmation.used_at is not None:
        return _earlier_result(session, confirmation)

    # The time now, and not when the transaction started, because the lock may have waited.
    now = session.scalar(select(func.clock_timestamp()))
    if now >= confirmation.expires_at:
        raise RefusedError(
            Code.CONFIRMATION_EXPIRED, "The confirmation has expired. Preview the order again"
        )
    if current_cart.version != confirmation.cart_version:
        raise _stale(["your cart"])
    _hold_details_still(session, user_id)
    draft = _draft_order(session, user_id)
    changed = [
        description
        for part, description in _SNAPSHOT_PARTS.items()
        if draft.snapshot[part] != confirmation.snapshot[part]
    ]
    if changed:
        raise _stale(changed)

    confirmation.used_at = now
    if _needs_two_steps(confirmation) and confirmation.first_confirmation_id is None:
        second = _save_confirmation(session, user_id, draft, first=confirmation)
        return Placement(confirmation=_view_confirmation(second))
    order = _save_order(session, confirmation, draft, simulation)
    cart.clear_cart(session, user_id)
    return Placement(order=_view_order(order))


def list_orders(session: Session, user_id: uuid.UUID, limit: int, offset: int) -> OrderPage:
    """Return the user's orders, newest first."""
    total = session.scalars(
        select(func.count()).select_from(Order).where(Order.user_id == user_id)
    ).one()
    orders = session.scalars(
        select(Order)
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc(), Order.id)
        .limit(limit)
        .offset(offset)
        .options(selectinload(Order.items))
    )
    return OrderPage([_view_order(order) for order in orders], total)


def get_order(session: Session, user_id: uuid.UUID, order_id: uuid.UUID) -> OrderView:
    return _view_order(_load_order(session, user_id, order_id))


def cancel_order(
    session: Session, user_id: uuid.UUID, order_id: uuid.UUID, simulation: Simulation
) -> OrderView:
    """Cancel an order that has not left yet. Repeating it returns the same order."""
    # The lock settles races with the simulator and with other cancellations.
    order = _load_order(session, user_id, order_id, lock=True)
    lifecycle.cancel(session, order, simulation)
    return _view_order(order)


def _load_order(
    session: Session, user_id: uuid.UUID, order_id: uuid.UUID, *, lock: bool = False
) -> Order:
    query = select(Order).where(Order.id == order_id, Order.user_id == user_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    order = session.scalars(query).one_or_none()
    if order is None:
        # The same answer for another user's order, so that it reveals nothing.
        raise RefusedError(Code.ORDER_NOT_FOUND, "There is no such order")
    return order


def _draft_order(session: Session, user_id: uuid.UUID) -> _Draft:
    """Describe the order that the cart would make now, or say why it cannot be placed."""
    contents = cart.get_cart(session, user_id)
    if contents.restaurant is None:
        raise RefusedError(Code.CART_EMPTY, "Your cart is empty")
    if contents.problems:
        message = ". ".join(problem.message for problem in contents.problems)
        raise RefusedError(contents.problems[0].code, message)

    profile = load_profile(session, user_id)
    location = ("delivery_address", "city", "latitude", "longitude")
    missing = [name for name in location if getattr(profile, name) is None]
    if missing:
        raise ProfileIncompleteError(missing)
    # The slowest dish decides when the order is ready.
    eta = session.scalar(
        select(func.max(eta_minutes(profile)))
        .select_from(Cart)
        .join(CartItem, CartItem.cart_id == Cart.id)
        .join(Dish, Dish.id == CartItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Cart.user_id == user_id)
    )
    if eta is None:
        raise RefusedError(
            Code.NOT_DELIVERABLE,
            f"{contents.restaurant.id} does not deliver to your location",
        )
    snapshot = {
        "restaurant": {"id": contents.restaurant.id, "name": contents.restaurant.name},
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.name,
                "unit_price": str(item.unit_price),
                "quantity": item.quantity,
            }
            for item in contents.items
        ],
        "delivery": {
            "address": profile.delivery_address,
            "city": profile.city,
            "latitude": profile.latitude,
            "longitude": profile.longitude,
        },
        "restrictions": {"diet": profile.diet, "allergens": sorted(profile.allergens)},
    }
    return _Draft(contents.version, contents.total, eta, snapshot)


def _hold_details_still(session: Session, user_id: uuid.UUID) -> None:
    """Make changes to the profile, dishes and restaurant wait until this order is saved.

    Otherwise, a price or an allergy could change between the checks and the commit.
    """
    session.execute(
        select(Profile.user_id).where(Profile.user_id == user_id).with_for_update(read=True)
    )
    session.execute(
        select(Dish.id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .join(CartItem, CartItem.dish_id == Dish.id)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(Cart.user_id == user_id)
        .order_by(Dish.id)
        .with_for_update(read=True, of=[Dish, Restaurant])
    )


def _save_confirmation(
    session: Session, user_id: uuid.UUID, draft: _Draft, first: OrderConfirmation | None = None
) -> OrderConfirmation:
    confirmation = OrderConfirmation(
        # Random and unguessable: 122 bits from the operating system.
        id=uuid.uuid4(),
        user_id=user_id,
        first_confirmation_id=first.id if first else None,
        cart_version=draft.cart_version,
        amount=draft.total,
        eta_minutes=draft.eta_minutes,
        snapshot=draft.snapshot,
        created_at=func.now(),
        expires_at=func.now() + CONFIRMATION_LIFETIME,
    )
    session.add(confirmation)
    session.flush()
    return confirmation


def _save_order(
    session: Session, confirmation: OrderConfirmation, draft: _Draft, simulation: Simulation
) -> Order:
    delivery = draft.snapshot["delivery"]
    order = Order(
        user_id=confirmation.user_id,
        confirmation_id=confirmation.id,
        restaurant_id=draft.snapshot["restaurant"]["id"],
        restaurant_name=draft.snapshot["restaurant"]["name"],
        total_amount=draft.total,
        delivery_address=delivery["address"],
        delivery_city=delivery["city"],
        delivery_latitude=delivery["latitude"],
        delivery_longitude=delivery["longitude"],
        eta_minutes=draft.eta_minutes,
        next_step_at=func.now() + simulation.delay_after(OrderStatus.PLACED),
        items=[
            OrderItem(
                dish_id=item["dish_id"],
                dish_name=item["name"],
                unit_price=Decimal(item["unit_price"]),
                quantity=item["quantity"],
            )
            for item in draft.snapshot["items"]
        ],
    )
    session.add(order)
    session.flush()
    return order


def _earlier_result(session: Session, confirmation: OrderConfirmation) -> Placement:
    """Return what this confirmation led to when it was used."""
    order = session.scalars(
        select(Order).where(Order.confirmation_id == confirmation.id)
    ).one_or_none()
    if order is not None:
        return Placement(order=_view_order(order), is_repeat=True)
    second = session.scalars(
        select(OrderConfirmation).where(
            OrderConfirmation.first_confirmation_id == confirmation.id
        )
    ).one()
    if second.used_at is not None:
        return _earlier_result(session, second)
    return Placement(confirmation=_view_confirmation(second), is_repeat=True)


def _needs_two_steps(confirmation: OrderConfirmation) -> bool:
    return confirmation.amount > SECOND_CONFIRMATION_ABOVE


def _stale(changed: list[str]) -> RefusedError:
    return RefusedError(
        Code.CONFIRMATION_STALE,
        f"Since the preview, {' and '.join(changed)} changed. Preview the order again",
    )


def _view_confirmation(confirmation: OrderConfirmation) -> ConfirmationView:
    snapshot = confirmation.snapshot
    return ConfirmationView(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        step=1 if confirmation.first_confirmation_id is None else 2,
        total_steps=2 if _needs_two_steps(confirmation) else 1,
        restaurant=OrderRestaurant(**snapshot["restaurant"]),
        items=[
            OrderLine(**(item | {"unit_price": Decimal(item["unit_price"])}))
            for item in snapshot["items"]
        ],
        total=confirmation.amount,
        delivery=Delivery(**snapshot["delivery"]),
        eta_minutes=confirmation.eta_minutes,
    )


def _view_order(order: Order) -> OrderView:
    return OrderView(
        id=order.id,
        status=order.status,
        can_cancel=order.status in lifecycle.CANCELLABLE,
        placed_at=order.created_at,
        accepted_at=order.accepted_at,
        preparing_at=order.preparing_at,
        out_for_delivery_at=order.out_for_delivery_at,
        delivered_at=order.delivered_at,
        cancelled_at=order.cancelled_at,
        restaurant=OrderRestaurant(order.restaurant_id, order.restaurant_name),
        items=[
            OrderLine(item.dish_id, item.dish_name, item.unit_price, item.quantity)
            for item in sorted(order.items, key=lambda item: item.dish_id)
        ],
        total=order.total_amount,
        delivery=Delivery(
            order.delivery_address,
            order.delivery_city,
            order.delivery_latitude,
            order.delivery_longitude,
        ),
        eta_minutes=order.eta_minutes,
    )
