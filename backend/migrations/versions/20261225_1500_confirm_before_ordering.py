"""confirm before ordering

A confirmation now comes before its order, and holds what the user approved. Orders keep a
copy of the delivery details. The three tables are rebuilt, because rows in the old form
lack details that cannot be made up. The migration stops if there are any.

Revision ID: c4e71b9a52d3
Revises: a83d5f20c6e1
Create Date: 2026-12-25 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4e71b9a52d3"
down_revision: str | Sequence[str] | None = "a83d5f20c6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = (
    "'pending_confirmation', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled'"
)
NEW_STATUSES = "'placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled'"

# Rejects an update, except to the columns named as arguments of the trigger.
KEEP_ROW = """
CREATE FUNCTION keep_row() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    -- Without arguments TG_ARGV is NULL, which would make every comparison NULL too.
    may_change text[] := coalesce(TG_ARGV, '{}');
BEGIN
    IF to_jsonb(NEW) - may_change IS DISTINCT FROM to_jsonb(OLD) - may_change THEN
        RAISE EXCEPTION '% rows cannot be changed', TG_TABLE_NAME
            USING ERRCODE = 'check_violation', CONSTRAINT = TG_NAME;
    END IF;
    RETURN NEW;
END $$
"""


def upgrade() -> None:
    drop_empty_tables()
    op.create_table(
        "order_confirmations",
        id_column(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("first_confirmation_id", sa.Uuid(), nullable=True),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("eta_minutes", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        time_column("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "amount > 0 AND amount <> 'NaN'", name=op.f("ck_order_confirmations_amount_positive")
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND expires_at <= created_at + interval '5 minutes'",
            name=op.f("ck_order_confirmations_expires_within_5_minutes"),
        ),
        sa.CheckConstraint(
            "used_at >= created_at AND used_at < expires_at",
            name=op.f("ck_order_confirmations_used_in_time"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_order_confirmations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["first_confirmation_id", "user_id", "amount"],
            ["order_confirmations.id", "order_confirmations.user_id", "order_confirmations.amount"],
            name="fk_order_confirmations_first",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_confirmations")),
        sa.UniqueConstraint(
            "id", "user_id", "amount", name=op.f("uq_order_confirmations_id_user_id_amount")
        ),
        sa.UniqueConstraint(
            "first_confirmation_id", name=op.f("uq_order_confirmations_first_confirmation_id")
        ),
    )
    op.create_index(op.f("ix_order_confirmations_user_id"), "order_confirmations", ["user_id"])
    op.create_table(
        "orders",
        id_column(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("confirmation_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(20), nullable=False),
        sa.Column("restaurant_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(30), server_default="placed", nullable=False),
        sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("delivery_address", sa.String(300), nullable=False),
        sa.Column("delivery_city", sa.String(100), nullable=False),
        sa.Column("delivery_latitude", sa.Double(), nullable=False),
        sa.Column("delivery_longitude", sa.Double(), nullable=False),
        sa.Column("eta_minutes", sa.Integer(), nullable=False),
        time_column("created_at"),
        time_column("updated_at"),
        sa.CheckConstraint(f"status IN ({NEW_STATUSES})", name=op.f("ck_orders_status_valid")),
        sa.CheckConstraint(
            "total_amount > 0 AND total_amount <> 'NaN'",
            name=op.f("ck_orders_total_amount_positive"),
        ),
        sa.CheckConstraint(
            "btrim(delivery_address) <> ''", name=op.f("ck_orders_delivery_address_not_blank")
        ),
        sa.CheckConstraint(
            "delivery_latitude BETWEEN -90 AND 90", name=op.f("ck_orders_delivery_latitude_range")
        ),
        sa.CheckConstraint(
            "delivery_longitude BETWEEN -180 AND 180",
            name=op.f("ck_orders_delivery_longitude_range"),
        ),
        sa.CheckConstraint("eta_minutes > 0", name=op.f("ck_orders_eta_minutes_positive")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_orders_user_id_users")),
        sa.ForeignKeyConstraint(
            ["confirmation_id", "user_id", "total_amount"],
            ["order_confirmations.id", "order_confirmations.user_id", "order_confirmations.amount"],
            name="fk_orders_confirmation",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_orders_restaurant_id_restaurants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("confirmation_id", name=op.f("uq_orders_confirmation_id")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_orders_restaurant_id_id")),
    )
    op.create_index("ix_orders_user_id_created_at", "orders", ["user_id", "created_at"])
    create_order_items()

    op.execute(KEEP_ROW)
    for name, table, rule in (
        ("orders_keep_details", "orders", "EXECUTE FUNCTION keep_row('status', 'updated_at')"),
        ("order_items_keep", "order_items", "EXECUTE FUNCTION keep_row()"),
        (
            "order_confirmations_keep_details",
            "order_confirmations",
            "EXECUTE FUNCTION keep_row('used_at')",
        ),
        (
            "order_confirmations_use_once",
            "order_confirmations",
            "WHEN (OLD.used_at IS NOT NULL) EXECUTE FUNCTION keep_row()",
        ),
    ):
        op.execute(f"CREATE TRIGGER {name} BEFORE UPDATE ON {table} FOR EACH ROW {rule}")


def downgrade() -> None:
    drop_empty_tables()
    op.execute("DROP FUNCTION keep_row()")
    op.create_table(
        "orders",
        id_column(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), server_default="pending_confirmation", nullable=False),
        sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        time_column("created_at"),
        time_column("updated_at"),
        sa.CheckConstraint(
            "CASE status WHEN 'pending_confirmation' THEN confirmed_at IS NULL"
            " WHEN 'cancelled' THEN true ELSE confirmed_at IS NOT NULL END",
            name=op.f("ck_orders_confirmed_before_progress"),
        ),
        sa.CheckConstraint(f"status IN ({OLD_STATUSES})", name=op.f("ck_orders_status_valid")),
        sa.CheckConstraint(
            "total_amount > 0 AND total_amount <> 'NaN'",
            name=op.f("ck_orders_total_amount_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_orders_restaurant_id_restaurants")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_orders_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_orders_restaurant_id_id")),
        sa.UniqueConstraint("user_id", "id", name=op.f("uq_orders_user_id_id")),
    )
    op.create_index("ix_orders_user_id_created_at", "orders", ["user_id", "created_at"])
    op.create_table(
        "order_confirmations",
        id_column(),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(30), server_default="pending", nullable=False),
        time_column("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        *(
            sa.CheckConstraint(rule, name=op.f(f"ck_order_confirmations_{name}"))
            for name, rule in (
                ("resolved_unless_pending", "(status = 'pending') = (resolved_at IS NULL)"),
                ("amount_positive", "amount > 0 AND amount <> 'NaN'"),
                ("confirmed_before_expiry", "status <> 'confirmed' OR resolved_at < expires_at"),
                ("status_valid", "status IN ('pending', 'confirmed', 'rejected', 'expired')"),
                ("expires_after_creation", "expires_at > created_at"),
                ("expires_eventually", "expires_at < 'infinity'"),
                ("resolved_after_creation", "resolved_at >= created_at"),
            )
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "user_id"],
            ["orders.id", "orders.user_id"],
            name="fk_order_confirmations_order_owner",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_confirmations")),
    )
    op.create_index("ix_order_confirmations_order_id", "order_confirmations", ["order_id"])
    op.create_index(
        "uq_order_confirmations_one_pending",
        "order_confirmations",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    create_order_items()


def drop_empty_tables() -> None:
    """Drop the order tables, or stop without changing anything if they hold any rows."""
    op.execute("LOCK TABLE orders, order_items, order_confirmations")
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT FROM orders) OR EXISTS (SELECT FROM order_confirmations) THEN
                RAISE EXCEPTION 'orders and order_confirmations must be empty to migrate';
            END IF;
        END $$
        """
    )
    op.execute("DROP TABLE order_items, orders, order_confirmations")


def create_order_items() -> None:
    """The same in both forms. It is rebuilt only because it refers to orders."""
    op.create_table(
        "order_items",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(20), nullable=False),
        sa.Column("restaurant_id", sa.String(20), nullable=False),
        sa.Column("dish_name", sa.String(200), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "btrim(dish_name) <> ''", name=op.f("ck_order_items_dish_name_not_blank")
        ),
        sa.CheckConstraint(
            "unit_price > 0 AND unit_price <> 'NaN'",
            name=op.f("ck_order_items_unit_price_positive"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_order_items_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_order_items_dish",
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "restaurant_id"],
            ["orders.id", "orders.restaurant_id"],
            name="fk_order_items_order",
        ),
        sa.PrimaryKeyConstraint("order_id", "dish_id", name=op.f("pk_order_items")),
    )
    op.create_index(op.f("ix_order_items_dish_id"), "order_items", ["dish_id"])


def id_column() -> sa.Column:
    return sa.Column(
        "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
    )


def time_column(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )
