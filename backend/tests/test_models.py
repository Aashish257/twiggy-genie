"""Constraint tests. They use SQL directly to prove that PostgreSQL enforces each rule."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.models import (
    Cart,
    CartItem,
    Diet,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    Profile,
    User,
)

pytestmark = pytest.mark.integration

ALICE = "00000000-0000-0000-0000-00000000000a"
BOB = "00000000-0000-0000-0000-00000000000b"
CART = "00000000-0000-0000-0000-0000000000c1"
ORDER = "00000000-0000-0000-0000-0000000000d1"

RESTAURANT = "INSERT INTO restaurants VALUES ('{id}', 'Name', 'Pune', 'Thai', '', {lat}, 73, {rating}, '{hours}', true, {band})"
DISH = "INSERT INTO dishes VALUES ('{id}', '{restaurant}', '{name}', '{veg}', {jain}, {spice}, {allergens}, {price}, 10, 4.5)"


def restaurant(**values: object) -> str:
    defaults = {"id": "R900", "lat": 18, "rating": 4.5, "hours": "18:00-02:00", "band": 1}
    return RESTAURANT.format(**defaults | values)


def dish(**values: object) -> str:
    defaults = {
        "id": "D9000", "restaurant": "R901", "name": "Dish", "veg": "veg", "jain": "false",
        "spice": 0, "allergens": "'{}'", "price": "100.50",
    }  # fmt: skip
    return DISH.format(**defaults | values)


def profile(columns: str, values: str) -> str:
    return f"INSERT INTO profiles (user_id, {columns}) VALUES ('{BOB}', {values})"


def order(columns: str, values: str) -> str:
    return (
        f"INSERT INTO orders (user_id, restaurant_id, {columns}) VALUES ('{ALICE}', 'R901', {values})"
    )


def order_item(dish_id: str = "D9001", restaurant_id: str = "R901", price: str = "1", qty: int = 1) -> str:
    return (
        "INSERT INTO order_items (order_id, dish_id, restaurant_id, dish_name, unit_price, quantity) "
        f"VALUES ('{ORDER}', '{dish_id}', '{restaurant_id}', 'Dish', {price}, {qty})"
    )


def cart_item(dish_id: str = "D9001", restaurant_id: str = "R901", qty: int = 1) -> str:
    return f"INSERT INTO cart_items VALUES ('{CART}', '{dish_id}', '{restaurant_id}', {qty})"


def confirmation(
    user: str = ALICE, status: str = "pending", expires: str = "5 min", resolved: str = "NULL"
) -> str:
    return (
        "INSERT INTO order_confirmations (order_id, user_id, amount, status, expires_at, resolved_at) "
        f"VALUES ('{ORDER}', '{user}', 100, '{status}', now() + interval '{expires}', {resolved})"
    )


@pytest.fixture
def db(session: Session) -> Session:
    """Two users, two restaurants with a dish each, and Alice's cart and unconfirmed order."""
    for statement in (
        f"INSERT INTO users (id, email) VALUES ('{ALICE}', 'alice@example.com'), ('{BOB}', 'bob@example.com')",
        restaurant(id="R901"),
        restaurant(id="R902"),
        dish(id="D9001", restaurant="R901"),
        dish(id="D9002", restaurant="R902"),
        f"INSERT INTO carts (id, user_id, restaurant_id) VALUES ('{CART}', '{ALICE}', 'R901')",
        f"INSERT INTO orders (id, user_id, restaurant_id, total_amount) VALUES ('{ORDER}', '{ALICE}', 'R901', 100)",
    ):
        session.execute(text(statement))
    return session


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO users (email) VALUES ('no-password@example.com')",
        "INSERT INTO users (email, password_hash) VALUES ('c@example.com', '$argon2id$example')",
        *(profile("diet", f"'{diet}'") for diet in ("veg", "jain", "eggetarian", "nonveg")),
        *(profile("diet, max_spice_level", f"'veg', {level}") for level in (0, 5)),
        profile("city", "'Pune'"),
        profile("delivery_address, latitude, longitude", "'12 MG Road', 12.97, 77.6"),
        *(dish(spice=level) for level in range(6)),
        dish(jain="true"),
        dish(allergens="'{peanut,tree_nut}'"),
        restaurant(),
        cart_item(),
        order_item(),
        order("total_amount, status, confirmed_at", "1, 'confirmed', now()"),
        order("total_amount, status", "1, 'cancelled'"),
        confirmation(),
        confirmation(status="confirmed", resolved="now() + interval '4 min'"),
        confirmation(status="expired", resolved="now() + interval '6 min'"),
    ],
)
def test_valid_rows_are_accepted(db: Session, statement: str) -> None:
    db.execute(text(statement))


@pytest.mark.parametrize(
    ("constraint", "statement"),
    [
        ("uq_users_email_lower", "INSERT INTO users (email) VALUES ('ALICE@example.com')"),
        (
            "ck_users_password_hash_is_argon2id",
            "INSERT INTO users (email, password_hash) VALUES ('c@example.com', 'plaintext')",
        ),
        ("ck_users_email_not_blank", "INSERT INTO users (email) VALUES (' ')"),
        ("ck_profiles_diet_valid", profile("diet", "'vegan'")),
        ("ck_profiles_allergens_valid", profile("diet, allergens", "'veg', '{peanuts}'")),
        ("ck_profiles_allergens_valid", profile("diet, allergens", "'veg', '{NULL}'")),
        ("ck_profiles_max_spice_level_range", profile("diet, max_spice_level", "'veg', 6")),
        ("ck_profiles_budget_positive", profile("diet, budget", "'veg', 0")),
        ("ck_profiles_delivery_address_not_blank", profile("delivery_address", "' '")),
        ("ck_profiles_latitude_range", profile("latitude, longitude", "91, 77")),
        ("ck_profiles_longitude_range", profile("latitude, longitude", "12, 'NaN'")),
        ("ck_profiles_coordinates_together", profile("latitude", "12")),
        ("ck_profiles_coordinates_together", profile("longitude", "77")),
        ("pk_restaurants", restaurant(id="R901")),
        ("ck_restaurants_lat_range", restaurant(lat=91)),
        ("ck_restaurants_lat_range", restaurant(lat="'NaN'")),
        ("ck_restaurants_rating_range", restaurant(rating=5.1)),
        ("ck_restaurants_price_band_range", restaurant(band=5)),
        ("ck_restaurants_open_hours_format", restaurant(hours="25:00-26:00")),
        ("pk_dishes", dish(id="D9001")),
        ("fk_dishes_restaurant_id_restaurants", dish(restaurant="R999")),
        ("ck_dishes_name_not_blank", dish(name=" ")),
        ("ck_dishes_veg_type_valid", dish(veg="vegan")),
        ("ck_dishes_jain_is_veg", dish(veg="egg", jain="true")),
        ("ck_dishes_spice_level_range", dish(spice=6)),
        ("ck_dishes_spice_level_range", dish(spice=-1)),
        ("ck_dishes_allergens_valid", dish(allergens="'{nuts}'")),
        ("ck_dishes_price_positive", dish(price=0)),
        ("ck_dishes_price_positive", dish(price="'NaN'")),
        ("uq_carts_user_id", f"INSERT INTO carts (user_id) VALUES ('{ALICE}')"),
        ("ck_cart_items_quantity_positive", cart_item(qty=0)),
        ("fk_cart_items_dish", cart_item(dish_id="D9002")),
        ("fk_cart_items_cart", cart_item(dish_id="D9002", restaurant_id="R902")),
        ("ck_orders_status_valid", order("total_amount, status, confirmed_at", "1, 'lost', now()")),
        ("ck_orders_total_amount_positive", order("total_amount", "-1")),
        *(
            ("ck_orders_confirmed_before_progress", order("total_amount, status", f"1, '{status}'"))
            for status in ("confirmed", "preparing", "out_for_delivery", "delivered")
        ),
        ("ck_orders_confirmed_before_progress", order("total_amount, confirmed_at", "1, now()")),
        ("ck_order_items_unit_price_positive", order_item(price="0")),
        ("ck_order_items_quantity_positive", order_item(qty=0)),
        ("fk_order_items_dish", order_item(dish_id="D9002")),
        ("fk_order_items_order", order_item(dish_id="D9002", restaurant_id="R902")),
        ("fk_order_confirmations_order_owner", confirmation(user=BOB)),
        ("ck_order_confirmations_expires_after_creation", confirmation(expires="0")),
        (
            "ck_order_confirmations_expires_eventually",
            confirmation().replace("now() + interval '5 min'", "'infinity'"),
        ),
        (
            "ck_order_confirmations_resolved_after_creation",
            confirmation(status="confirmed", resolved="now() - interval '1 day'"),
        ),
        ("ck_order_confirmations_resolved_unless_pending", confirmation(status="confirmed")),
        ("ck_order_confirmations_resolved_unless_pending", confirmation(resolved="now()")),
        (
            "ck_order_confirmations_confirmed_before_expiry",
            confirmation(status="confirmed", resolved="now() + interval '5 min'"),
        ),
        ("fk_orders_user_id_users", f"DELETE FROM users WHERE id = '{ALICE}'"),
    ],
)  # fmt: skip
def test_invalid_rows_are_rejected(db: Session, constraint: str, statement: str) -> None:
    with pytest.raises(DBAPIError) as error:
        db.execute(text(statement))

    assert error.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize(
    ("constraint", "statement"),
    [
        ("pk_cart_items", cart_item()),
        ("pk_order_items", order_item()),
        ("uq_order_confirmations_one_pending", confirmation()),
        ("pk_profiles", profile("diet", "'veg'")),
    ],
)
def test_duplicates_are_rejected(db: Session, constraint: str, statement: str) -> None:
    db.execute(text(statement))
    with pytest.raises(DBAPIError) as error:
        db.execute(text(statement))

    assert error.value.orig.diag.constraint_name == constraint


def test_order_keeps_its_prices_when_the_menu_changes(db: Session) -> None:
    dish = db.get_one(Dish, "D9001")
    user = User(email="carol@example.com")
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, diet=Diet.EGGETARIAN, allergens=["peanut"]))
    db.add(
        Cart(
            user_id=user.id, restaurant_id="R901", items=[CartItem(dish_id="D9001", quantity=3)]
        )
    )
    order = Order(
        user_id=user.id,
        restaurant_id="R901",
        total_amount=dish.price * 3,
        items=[OrderItem(dish_id=dish.id, dish_name=dish.name, unit_price=dish.price, quantity=3)],
    )
    db.add(order)
    db.flush()
    db.add(
        OrderConfirmation(
            order_id=order.id,
            user_id=user.id,
            amount=order.total_amount,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
    )

    dish.price = Decimal("999.99")
    dish.name = "Renamed"
    db.commit()
    db.expire_all()

    item = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).one()
    assert (item.dish_name, item.unit_price) == ("Dish", Decimal("100.50"))
    assert order.total_amount == Decimal("301.50")
    assert order.status is OrderStatus.PENDING_CONFIRMATION
