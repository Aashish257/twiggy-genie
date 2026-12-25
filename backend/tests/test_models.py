"""Constraint tests. They use SQL directly to prove that PostgreSQL enforces each rule."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration

ALICE = "00000000-0000-0000-0000-00000000000a"
BOB = "00000000-0000-0000-0000-00000000000b"
CART = "00000000-0000-0000-0000-0000000000c1"
ORDER = "00000000-0000-0000-0000-0000000000d1"
USED = "00000000-0000-0000-0000-0000000000e1"  # The confirmation that placed ORDER.
UNUSED = "00000000-0000-0000-0000-0000000000e2"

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


def order(**changes: str) -> str:
    """An order for the second confirmation in the db fixture, which has none yet."""
    values = {
        "user_id": f"'{ALICE}'",
        "confirmation_id": f"'{UNUSED}'",
        "restaurant_id": "'R901'",
        "restaurant_name": "'Restaurant'",
        "total_amount": "100",
        "delivery_address": "'12 MG Road'",
        "delivery_city": "'Pune'",
        "delivery_latitude": "18.5",
        "delivery_longitude": "73.8",
        "eta_minutes": "30",
    } | changes
    return f"INSERT INTO orders ({', '.join(values)}) VALUES ({', '.join(values.values())})"


def order_item(dish_id: str = "D9001", restaurant_id: str = "R901", price: str = "1", qty: int = 1) -> str:
    return (
        "INSERT INTO order_items (order_id, dish_id, restaurant_id, dish_name, unit_price, quantity) "
        f"VALUES ('{ORDER}', '{dish_id}', '{restaurant_id}', 'Dish', {price}, {qty})"
    )


def cart_item(dish_id: str = "D9001", restaurant_id: str = "R901", qty: int = 1) -> str:
    return f"INSERT INTO cart_items VALUES ('{CART}', '{dish_id}', '{restaurant_id}', {qty})"


def confirmation(
    user: str = ALICE,
    amount: str = "100",
    expires: str = "now() + interval '5 min'",
    used: str = "NULL",
    first: str = "NULL",
) -> str:
    return (
        "INSERT INTO order_confirmations (user_id, first_confirmation_id, cart_version, amount,"
        " eta_minutes, snapshot, expires_at, used_at) "
        f"VALUES ('{user}', {first}, 1, {amount}, 30, '{{}}', {expires}, {used})"
    )


@pytest.fixture
def db(session: Session) -> Session:
    """Two users, two restaurants with a dish each, and Alice's cart, confirmations and order."""
    for statement in (
        f"INSERT INTO users (id, email) VALUES ('{ALICE}', 'alice@example.com'), ('{BOB}', 'bob@example.com')",
        restaurant(id="R901"),
        restaurant(id="R902"),
        dish(id="D9001", restaurant="R901"),
        dish(id="D9002", restaurant="R902"),
        f"INSERT INTO carts (id, user_id, restaurant_id) VALUES ('{CART}', '{ALICE}', 'R901')",
        confirmation().replace("(user_id", "(id, user_id").replace("VALUES (", f"VALUES ('{USED}', "),
        confirmation().replace("(user_id", "(id, user_id").replace("VALUES (", f"VALUES ('{UNUSED}', "),
        f"UPDATE order_confirmations SET used_at = now() WHERE id = '{USED}'",
        order(id=f"'{ORDER}'", confirmation_id=f"'{USED}'"),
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
        *(
            order(status=f"'{status}'")
            for status in ("placed", "preparing", "out_for_delivery", "delivered", "cancelled")
        ),
        confirmation(),
        confirmation(used="now() + interval '4 min'"),
        confirmation(first=f"'{USED}'"),
        # The status is the only part of an order that changes.
        f"UPDATE orders SET status = 'preparing', updated_at = now() WHERE id = '{ORDER}'",
        f"UPDATE order_confirmations SET used_at = now() WHERE id = '{UNUSED}'",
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
        ("ck_orders_status_valid", order(status="'pending_confirmation'")),
        ("ck_orders_total_amount_positive", order(total_amount="-1")),
        ("ck_orders_delivery_address_not_blank", order(delivery_address="' '")),
        ("ck_orders_delivery_latitude_range", order(delivery_latitude="91")),
        ("ck_orders_delivery_longitude_range", order(delivery_longitude="'NaN'")),
        ("ck_orders_eta_minutes_positive", order(eta_minutes="0")),
        ("fk_orders_confirmation", order(confirmation_id="gen_random_uuid()")),
        ("fk_orders_confirmation", order(user_id=f"'{BOB}'")),
        ("fk_orders_confirmation", order(total_amount="99")),
        ("uq_orders_confirmation_id", order(confirmation_id=f"'{USED}'")),
        *(
            ("orders_keep_details", f"UPDATE orders SET {change}")
            for change in (
                "total_amount = 1",
                "delivery_address = 'Elsewhere'",
                "restaurant_name = 'Other'",
                f"user_id = '{BOB}'",
                "created_at = now() - interval '1 day'",
            )
        ),
        ("ck_order_items_unit_price_positive", order_item(price="0")),
        ("ck_order_items_quantity_positive", order_item(qty=0)),
        ("fk_order_items_dish", order_item(dish_id="D9002")),
        ("fk_order_items_order", order_item(dish_id="D9002", restaurant_id="R902")),
        ("ck_order_confirmations_amount_positive", confirmation(amount="0")),
        ("ck_order_confirmations_expires_within_5_minutes", confirmation(expires="now()")),
        ("ck_order_confirmations_expires_within_5_minutes", confirmation(expires="'infinity'")),
        (
            "ck_order_confirmations_expires_within_5_minutes",
            confirmation(expires="now() + interval '301 sec'"),
        ),
        ("ck_order_confirmations_used_in_time", confirmation(used="now() - interval '1 sec'")),
        ("ck_order_confirmations_used_in_time", confirmation(used="now() + interval '5 min'")),
        ("fk_order_confirmations_first", confirmation(user=BOB, first=f"'{USED}'")),
        ("fk_order_confirmations_first", confirmation(amount="99", first=f"'{USED}'")),
        *(
            (
                "order_confirmations_keep_details",
                f"UPDATE order_confirmations SET {change} WHERE id = '{UNUSED}'",
            )
            for change in ("cart_version = 2", "snapshot = '[]'", "expires_at = created_at + interval '1 s'")
        ),
        *(
            (
                "order_confirmations_use_once",
                f"UPDATE order_confirmations SET used_at = {value} WHERE id = '{USED}'",
            )
            for value in ("NULL", "now() + interval '1 min'")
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
        ("uq_order_confirmations_first_confirmation_id", confirmation(first=f"'{USED}'")),
        ("pk_profiles", profile("diet", "'veg'")),
    ],
)
def test_duplicates_are_rejected(db: Session, constraint: str, statement: str) -> None:
    db.execute(text(statement))
    with pytest.raises(DBAPIError) as error:
        db.execute(text(statement))

    assert error.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("change", ["unit_price = 2", "quantity = 9", "dish_name = 'Other'"])
def test_order_items_cannot_be_changed(db: Session, change: str) -> None:
    db.execute(text(order_item()))
    with pytest.raises(DBAPIError) as error:
        db.execute(text(f"UPDATE order_items SET {change}"))

    assert error.value.orig.diag.constraint_name == "order_items_keep"
