"""The database rules for the lifecycle and items of an order, tested with SQL."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.test_models import ORDER, db, order_item  # noqa: F401

pytestmark = pytest.mark.integration

STEPS = ["accepted", "preparing", "out_for_delivery", "delivered"]
STATUSES = ["placed", *STEPS, "cancelled"]
ALLOWED = {
    *zip(["placed", *STEPS], STEPS),
    ("placed", "cancelled"),
    ("accepted", "cancelled"),
    ("preparing", "cancelled"),
}


def move(session: Session, status: str) -> None:
    """Change the status and record the time, as the application will."""
    next_step = "NULL" if status in ("delivered", "cancelled") else "now()"
    time = "" if status == "placed" else f", {status}_at = now()"
    session.execute(text(f"UPDATE orders SET status = '{status}', next_step_at = {next_step}{time}"))


def move_to(session: Session, status: str) -> None:
    path = ["cancelled"] if status == "cancelled" else STEPS[: STATUSES.index(status)]
    for step in path:
        move(session, step)


def assert_rejected(session: Session, constraint: str, statement: str) -> None:
    with pytest.raises(DBAPIError) as error:
        session.execute(text(statement))
    assert error.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("new", STATUSES)
@pytest.mark.parametrize("old", STATUSES)
def test_only_the_steps_of_the_lifecycle_are_allowed(db: Session, old: str, new: str) -> None:  # noqa: F811
    move_to(db, old)
    if (old, new) in ALLOWED:
        move(db, new)
        assert db.scalar(text("SELECT status FROM orders")) == new
    elif old != new:
        with pytest.raises(DBAPIError) as error:
            move(db, new)
        assert error.value.orig.diag.constraint_name == "orders_check_step"


@pytest.mark.parametrize(
    ("constraint", "change"),
    [
        ("ck_orders_times_match_status", "status = 'accepted'"),
        ("ck_orders_times_match_status", "accepted_at = now()"),
        ("ck_orders_times_match_status", "status = 'cancelled', next_step_at = NULL"),
        (
            "ck_orders_times_in_order",
            "status = 'accepted', accepted_at = created_at - interval '1 second'",
        ),
        ("ck_orders_next_step_unless_final", "next_step_at = NULL"),
        ("ck_orders_next_step_unless_final", "status = 'cancelled', cancelled_at = now()"),
    ],
)
def test_times_must_agree_with_the_status(db: Session, constraint: str, change: str) -> None:  # noqa: F811
    assert_rejected(db, constraint, f"UPDATE orders SET {change}")


@pytest.mark.parametrize("value", ["NULL", "now() + interval '1 second'"])
@pytest.mark.parametrize("step", STEPS)
def test_recorded_times_are_never_rewritten(db: Session, step: str, value: str) -> None:  # noqa: F811
    move_to(db, step)
    assert_rejected(db, "orders_check_step", f"UPDATE orders SET {step}_at = {value}")


def in_a_later_transaction(session: Session) -> None:
    """Make the order look as if an earlier transaction had created it."""
    session.execute(text("SET LOCAL session_replication_role = replica"))
    session.execute(text("UPDATE orders SET created_at = now() - interval '1 microsecond'"))
    session.execute(text("SET LOCAL session_replication_role = origin"))


def test_items_can_be_added_only_while_the_order_is_created(db: Session) -> None:  # noqa: F811
    db.execute(text(order_item(price="100")))
    db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))  # The checks that run at the commit.

    in_a_later_transaction(db)
    # A different dish from the same restaurant, so that no other rule is broken.
    db.execute(
        text(
            "INSERT INTO dishes SELECT 'D9003', restaurant_id, name, veg_type, jain_friendly,"
            " spice_level, allergens, price, prep_minutes, rating FROM dishes WHERE id = 'D9001'"
        )
    )
    assert_rejected(db, "order_items_fixed", order_item(dish_id="D9003"))


@pytest.mark.parametrize("later", [False, True])
def test_items_cannot_be_deleted(db: Session, later: bool) -> None:  # noqa: F811
    db.execute(text(order_item()))
    if later:
        in_a_later_transaction(db)
    assert_rejected(db, "order_items_fixed", "DELETE FROM order_items")


@pytest.mark.parametrize("items", [[], [order_item(price="99.99")], [order_item(price="100", qty=2)]])
def test_items_must_add_up_to_the_total(db: Session, items: list[str]) -> None:  # noqa: F811
    for item in items:
        db.execute(text(item))
    assert_rejected(db, "orders_total_matches_items", "SET CONSTRAINTS ALL IMMEDIATE")


def test_order_with_items_cannot_be_deleted(db: Session) -> None:  # noqa: F811
    db.execute(text(order_item()))
    assert_rejected(db, "fk_order_items_order", f"DELETE FROM orders WHERE id = '{ORDER}'")
