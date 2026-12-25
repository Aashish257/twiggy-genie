"""add order lifecycle

Revision ID: d92f6c0b41ae
Revises: c4e71b9a52d3
Create Date: 2026-12-26 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d92f6c0b41ae"
down_revision: str | Sequence[str] | None = "c4e71b9a52d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STEP_TIMES = ("accepted_at", "preparing_at", "out_for_delivery_at", "delivered_at", "cancelled_at")

CHECKS = {
    "status_valid": (
        "status IN ('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered',"
        " 'cancelled')"
    ),
    "times_match_status": (
        "CASE status"
        " WHEN 'placed' THEN num_nonnulls(accepted_at, preparing_at, out_for_delivery_at,"
        " delivered_at, cancelled_at) = 0"
        " WHEN 'accepted' THEN num_nonnulls(accepted_at) = 1 AND num_nonnulls(preparing_at,"
        " out_for_delivery_at, delivered_at, cancelled_at) = 0"
        " WHEN 'preparing' THEN num_nonnulls(accepted_at, preparing_at) = 2"
        " AND num_nonnulls(out_for_delivery_at, delivered_at, cancelled_at) = 0"
        " WHEN 'out_for_delivery' THEN num_nonnulls(accepted_at, preparing_at,"
        " out_for_delivery_at) = 3 AND num_nonnulls(delivered_at, cancelled_at) = 0"
        " WHEN 'delivered' THEN num_nonnulls(accepted_at, preparing_at, out_for_delivery_at,"
        " delivered_at) = 4 AND cancelled_at IS NULL"
        " WHEN 'cancelled' THEN cancelled_at IS NOT NULL"
        " AND num_nonnulls(out_for_delivery_at, delivered_at) = 0"
        " END"
    ),
    "times_in_order": (
        "accepted_at >= created_at AND preparing_at >= accepted_at"
        " AND out_for_delivery_at >= preparing_at AND delivered_at >= out_for_delivery_at"
        " AND cancelled_at >= greatest(created_at, accepted_at, preparing_at)"
    ),
    "next_step_unless_final": (
        "(status IN ('delivered', 'cancelled')) = (next_step_at IS NULL)"
    ),
}

FUNCTIONS = (
    # Allows only the steps of the lifecycle, and never rewrites a time that was recorded.
    """
    CREATE FUNCTION check_order_step() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.status = 'placed' AND NEW.created_at = now() THEN
                RETURN NEW;
            END IF;
        ELSIF (
            NEW.status = OLD.status
            OR (OLD.status, NEW.status) IN (
                ('placed', 'accepted'),
                ('accepted', 'preparing'),
                ('preparing', 'out_for_delivery'),
                ('out_for_delivery', 'delivered'),
                ('placed', 'cancelled'),
                ('accepted', 'cancelled'),
                ('preparing', 'cancelled')
            )
        ) AND NOT (
            OLD.accepted_at IS NOT NULL AND NEW.accepted_at IS DISTINCT FROM OLD.accepted_at
            OR OLD.preparing_at IS NOT NULL
                AND NEW.preparing_at IS DISTINCT FROM OLD.preparing_at
            OR OLD.out_for_delivery_at IS NOT NULL
                AND NEW.out_for_delivery_at IS DISTINCT FROM OLD.out_for_delivery_at
            OR OLD.delivered_at IS NOT NULL
                AND NEW.delivered_at IS DISTINCT FROM OLD.delivered_at
            OR OLD.cancelled_at IS NOT NULL
                AND NEW.cancelled_at IS DISTINCT FROM OLD.cancelled_at
        ) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'This order step is not allowed'
            USING ERRCODE = 'check_violation', CONSTRAINT = TG_NAME;
    END $$
    """,
    # now() is the start of the transaction, and an order's created_at cannot be chosen or
    # changed. They are equal only in the transaction that created the order.
    """
    CREATE FUNCTION check_order_item() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'INSERT' AND EXISTS (
            SELECT FROM orders WHERE id = NEW.order_id AND created_at = now()
        ) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'Items cannot be added to or deleted from an order'
            USING ERRCODE = 'check_violation', CONSTRAINT = TG_NAME;
    END $$
    """,
    """
    CREATE FUNCTION check_order_total() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.total_amount IS DISTINCT FROM (
            SELECT sum(unit_price * quantity) FROM order_items WHERE order_id = NEW.id
        ) THEN
            RAISE EXCEPTION 'The items do not add up to the order total'
                USING ERRCODE = 'check_violation', CONSTRAINT = TG_NAME;
        END IF;
        RETURN NULL;
    END $$
    """,
)

TRIGGERS = (
    "CREATE TRIGGER orders_check_step BEFORE INSERT OR UPDATE ON orders"
    " FOR EACH ROW EXECUTE FUNCTION check_order_step()",
    "CREATE TRIGGER order_items_fixed BEFORE INSERT OR DELETE ON order_items"
    " FOR EACH ROW EXECUTE FUNCTION check_order_item()",
    # Deferred to the commit, because an order is saved before its items.
    "CREATE CONSTRAINT TRIGGER orders_total_matches_items AFTER INSERT ON orders"
    " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_order_total()",
)


def upgrade() -> None:
    for name in STEP_TIMES:
        op.add_column("orders", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    # By default a step is due at once, so no order can be forgotten.
    op.add_column(
        "orders",
        sa.Column(
            "next_step_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
    )
    op.drop_constraint(op.f("ck_orders_status_valid"), "orders", type_="check")
    for name, rule in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_orders_{name}"), "orders", rule)
    op.create_index(
        "ix_orders_next_step_at",
        "orders",
        ["next_step_at"],
        postgresql_where=sa.text("next_step_at IS NOT NULL"),
    )
    keep_details_except("status", "updated_at", "next_step_at", *STEP_TIMES)
    for statement in FUNCTIONS + TRIGGERS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP FUNCTION check_order_step, check_order_item, check_order_total CASCADE")
    keep_details_except("status", "updated_at")
    op.drop_index("ix_orders_next_step_at", table_name="orders")
    for name in CHECKS:
        op.drop_constraint(op.f(f"ck_orders_{name}"), "orders", type_="check")
    op.create_check_constraint(
        op.f("ck_orders_status_valid"),
        "orders",
        "status IN ('placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')",
    )
    for name in ("next_step_at", *STEP_TIMES):
        op.drop_column("orders", name)


def keep_details_except(*columns: str) -> None:
    """Replace the trigger that rejects changes to every other column of an order."""
    arguments = ", ".join(f"'{column}'" for column in columns)
    op.execute("DROP TRIGGER orders_keep_details ON orders")
    op.execute(
        "CREATE TRIGGER orders_keep_details BEFORE UPDATE ON orders"
        f" FOR EACH ROW EXECUTE FUNCTION keep_row({arguments})"
    )
