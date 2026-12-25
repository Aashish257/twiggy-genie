"""The user's cart: at most one, holding dishes from a single restaurant.

Callers commit. The functions that change a cart lock its row first, so changes to the same
cart happen one after another, and they check everything before writing anything.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import delete, null, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Allergen, Cart, CartItem, Diet, Dish, Profile, Restaurant
from app.safety import (
    ProfileIncompleteError,
    dish_is_allowed,
    load_profile,
    stored_restrictions,
)

# Enough for an office lunch, while catching typing mistakes such as 100.
MAX_QUANTITY = 20


class Code(StrEnum):
    DISH_NOT_FOUND = "dish_not_found"
    NOT_IN_CART = "not_in_cart"
    DISH_NOT_ALLOWED = "dish_not_allowed"
    RESTAURANT_CLOSED = "restaurant_closed"
    DIFFERENT_RESTAURANT = "different_restaurant"
    QUANTITY_LIMIT = "quantity_limit"
    OVER_BUDGET = "over_budget"
    PROFILE_INCOMPLETE = "profile_incomplete"


class CartError(Exception):
    """The change was refused, and the cart is as it was."""

    def __init__(self, code: Code, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Problem:
    """Something to fix before ordering, for example because the profile has changed."""

    code: Code
    message: str
    dish_id: str | None = None


@dataclass(frozen=True)
class CartRestaurant:
    id: str
    name: str
    is_open: bool


@dataclass(frozen=True)
class CartLine:
    dish_id: str
    name: str
    unit_price: Decimal
    quantity: int

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class CartView:
    """A cart at current prices. It can be ordered only if there are no problems."""

    version: int
    restaurant: CartRestaurant | None
    items: list[CartLine]
    budget: Decimal | None
    problems: list[Problem]

    @property
    def total(self) -> Decimal:
        return sum((item.line_total for item in self.items), Decimal("0.00"))

    def quantity_of(self, dish_id: str) -> int:
        return next((item.quantity for item in self.items if item.dish_id == dish_id), 0)


def get_cart(session: Session, user_id: uuid.UUID) -> CartView:
    profile = load_profile(session, user_id)
    problems = []
    try:
        is_allowed = dish_is_allowed(stored_restrictions(profile))
    except ProfileIncompleteError as error:
        is_allowed = null()
        missing = ", ".join(error.missing)
        problems.append(Problem(Code.PROFILE_INCOMPLETE, f"Your profile is missing: {missing}"))

    # One query, so that the version always belongs to the items returned with it.
    rows = session.execute(
        select(
            Cart.version,
            Restaurant.id.label("restaurant_id"),
            Restaurant.name.label("restaurant_name"),
            Restaurant.is_open,
            Dish.id.label("dish_id"),
            Dish.name,
            Dish.price,
            Dish.allergens,
            CartItem.quantity,
            is_allowed.label("is_allowed"),
        )
        .outerjoin(Restaurant, Restaurant.id == Cart.restaurant_id)
        .outerjoin(CartItem, CartItem.cart_id == Cart.id)
        .outerjoin(Dish, Dish.id == CartItem.dish_id)
        .where(Cart.user_id == user_id)
        .order_by(Dish.id)
    ).all()
    lines = [row for row in rows if row.dish_id is not None]
    if not lines:
        version = rows[0].version if rows else 0
        return CartView(version, None, [], profile.budget, [])

    first = lines[0]
    restaurant = CartRestaurant(first.restaurant_id, first.restaurant_name, first.is_open)
    if not restaurant.is_open:
        problems.append(Problem(Code.RESTAURANT_CLOSED, f"{restaurant.id} is closed"))
    problems += [
        Problem(
            Code.DISH_NOT_ALLOWED,
            _why_not_allowed(profile, row.dish_id, row.allergens),
            row.dish_id,
        )
        for row in lines
        if row.is_allowed is False
    ]
    items = [CartLine(row.dish_id, row.name, row.price, row.quantity) for row in lines]
    cart = CartView(first.version, restaurant, items, profile.budget, problems)
    if cart.budget is not None and cart.total > cart.budget:
        problems.append(Problem(Code.OVER_BUDGET, _over_budget(cart.total, cart.budget)))
    return cart


def add_item(session: Session, user_id: uuid.UUID, dish_id: str, quantity: int) -> CartView:
    """Add a dish, on top of any that are already in the cart."""
    cart = _lock_cart(session, user_id)
    before = get_cart(session, user_id)
    return _set_quantity(session, cart, before, dish_id, before.quantity_of(dish_id) + quantity)


def update_item(session: Session, user_id: uuid.UUID, dish_id: str, quantity: int) -> CartView:
    """Replace the quantity of a dish that is in the cart."""
    cart = _lock_cart(session, user_id)
    before = get_cart(session, user_id)
    _check_in_cart(before, dish_id)
    return _set_quantity(session, cart, before, dish_id, quantity)


def remove_item(session: Session, user_id: uuid.UUID, dish_id: str) -> CartView:
    """Remove a dish. This always works, so that the user can fix any problem."""
    cart = _lock_cart(session, user_id)
    before = get_cart(session, user_id)
    _check_in_cart(before, dish_id)
    _delete_items(session, cart, [dish_id], is_last=len(before.items) == 1)
    return get_cart(session, user_id)


def clear_cart(session: Session, user_id: uuid.UUID) -> CartView:
    """Remove every dish. The user can then choose another restaurant."""
    cart = _lock_cart(session, user_id)
    before = get_cart(session, user_id)
    if before.items:
        _delete_items(session, cart, [item.dish_id for item in before.items], is_last=True)
    return get_cart(session, user_id)


def _lock_cart(session: Session, user_id: uuid.UUID) -> Cart:
    """Return the user's cart, created if needed, and make other changes to it wait."""
    session.execute(
        insert(Cart).values(user_id=user_id).on_conflict_do_nothing(index_elements=[Cart.user_id])
    )
    return session.scalars(
        select(Cart)
        .where(Cart.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def _check_in_cart(cart: CartView, dish_id: str) -> None:
    if not cart.quantity_of(dish_id):
        raise CartError(Code.NOT_IN_CART, f"{dish_id} is not in your cart")


def _set_quantity(
    session: Session, cart: Cart, before: CartView, dish_id: str, quantity: int
) -> CartView:
    """Check the dish against the current profile, catalog and budget, and then save it."""
    profile = load_profile(session, cart.user_id)
    dish = session.execute(
        select(
            Dish.price,
            Dish.allergens,
            Dish.restaurant_id,
            Restaurant.is_open,
            dish_is_allowed(stored_restrictions(profile)).label("is_allowed"),
        )
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Dish.id == dish_id)
    ).one_or_none()
    if dish is None:
        raise CartError(Code.DISH_NOT_FOUND, f"{dish_id} does not exist")
    if not dish.is_allowed:
        message = _why_not_allowed(profile, dish_id, dish.allergens)
        raise CartError(Code.DISH_NOT_ALLOWED, message)
    if not dish.is_open:
        raise CartError(Code.RESTAURANT_CLOSED, f"{dish.restaurant_id} is closed")
    if before.restaurant is not None and before.restaurant.id != dish.restaurant_id:
        raise CartError(
            Code.DIFFERENT_RESTAURANT,
            f"Your cart has dishes from {before.restaurant.id}, and {dish_id} is from"
            f" {dish.restaurant_id}. Clear the cart first",
        )
    if quantity > MAX_QUANTITY:
        raise CartError(
            Code.QUANTITY_LIMIT, f"You can order at most {MAX_QUANTITY} of the same dish"
        )
    old_quantity = before.quantity_of(dish_id)
    total = before.total + dish.price * (quantity - old_quantity)
    # A smaller order is always accepted, even if it is still over a budget that was lowered.
    if profile.budget is not None and total > profile.budget and total > before.total:
        raise CartError(Code.OVER_BUDGET, _over_budget(total, profile.budget))
    if quantity == old_quantity:
        return before

    cart.restaurant_id = dish.restaurant_id
    cart.version += 1
    session.flush()  # The item's foreign key needs the cart's restaurant to be saved first.
    session.execute(
        insert(CartItem)
        .values(
            cart_id=cart.id,
            dish_id=dish_id,
            restaurant_id=dish.restaurant_id,
            quantity=quantity,
        )
        .on_conflict_do_update(
            index_elements=[CartItem.cart_id, CartItem.dish_id], set_={"quantity": quantity}
        )
    )
    return get_cart(session, cart.user_id)


def _delete_items(
    session: Session, cart: Cart, dish_ids: Sequence[str], *, is_last: bool
) -> None:
    session.execute(
        delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id.in_(dish_ids))
    )
    if is_last:
        cart.restaurant_id = None
    cart.version += 1
    session.flush()


def _why_not_allowed(profile: Profile, dish_id: str, allergens: list[Allergen]) -> str:
    avoided = sorted(set(allergens) & set(profile.allergens))
    if avoided:
        return f"{dish_id} contains {', '.join(avoided)}, which your profile says to avoid"
    return f"{dish_id} does not suit your {Diet(profile.diet)} diet"


def _over_budget(total: Decimal, budget: Decimal) -> str:
    return f"The total of ₹{total} is over your budget of ₹{budget}"
