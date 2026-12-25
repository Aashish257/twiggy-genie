"""Database models. All money is in Indian rupees and stored as exact decimals.

Some composite unique constraints below repeat a primary key. They exist so that child
tables can use composite foreign keys, which make PostgreSQL itself guarantee that
related rows belong to the same user or restaurant.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class Allergen(StrEnum):
    DAIRY = "dairy"
    EGG = "egg"
    GLUTEN = "gluten"
    PEANUT = "peanut"
    SHELLFISH = "shellfish"
    SOY = "soy"
    TREE_NUT = "tree_nut"


class OrderStatus(StrEnum):
    PLACED = "placed"
    ACCEPTED = "accepted"
    PREPARING = "preparing"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


def _enum(enum: type[StrEnum]) -> Enum:
    """Store enum values as text. Each table adds its own check with _one_of()."""
    return Enum(
        enum,
        native_enum=False,
        create_constraint=False,
        length=30,
        values_callable=lambda members: [member.value for member in members],
    )


def _sql_list(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


def _one_of(column: str, enum: type[StrEnum]) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({_sql_list(enum)})", name=f"{column}_valid")


def _known_allergens() -> CheckConstraint:
    return CheckConstraint(
        f"allergens <@ ARRAY[{_sql_list(Allergen)}]::varchar[]", name="allergens_valid"
    )


def _positive_money(column: str) -> CheckConstraint:
    # PostgreSQL sorts NaN above every number, so "> 0" alone would accept it.
    return CheckConstraint(f"{column} > 0 AND {column} <> 'NaN'", name=f"{column}_positive")


def _not_blank(column: str) -> CheckConstraint:
    return CheckConstraint(f"btrim({column}) <> ''", name=f"{column}_not_blank")


Money = Annotated[Decimal, mapped_column(Numeric(10, 2))]
Rating = Annotated[Decimal, mapped_column(Numeric(2, 1))]
SmallInt = Annotated[int, mapped_column(SmallInteger)]
Timestamp = Annotated[datetime, mapped_column(DateTime(timezone=True))]
CreatedAt = Annotated[
    datetime, mapped_column(DateTime(timezone=True), server_default=func.now())
]
UpdatedAt = Annotated[
    datetime,
    mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now()),
]
UuidKey = Annotated[
    uuid.UUID,
    mapped_column(primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")),
]
Allergens = Annotated[
    list[str], mapped_column(ARRAY(String(20)), server_default=text("'{}'"))
]


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        _not_blank("email"),
        # Email addresses that differ only in case belong to the same account.
        Index("uq_users_email_lower", func.lower(text("email")), unique=True),
        # Rejects anything that is not an Argon2id hash, such as a plaintext password.
        CheckConstraint(
            "starts_with(password_hash, '$argon2id$')", name="password_hash_is_argon2id"
        ),
    )

    id: Mapped[UuidKey]
    email: Mapped[str] = mapped_column(String(320))
    # NULL means no password has been set, so the user cannot log in with one.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class Profile(Base):
    """Food preferences and delivery location. Each user has at most one profile.

    NULL means that the user has not said. It must never be treated as "no restrictions".
    """

    __tablename__ = "profiles"
    __table_args__ = (
        _one_of("diet", Diet),
        _known_allergens(),
        CheckConstraint("max_spice_level BETWEEN 0 AND 5", name="max_spice_level_range"),
        _not_blank("delivery_address"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)", name="coordinates_together"
        ),
        _positive_money("budget"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    diet: Mapped[Diet | None] = mapped_column(_enum(Diet))
    # An empty list means "no allergies". There is no default, so NULL stays distinct.
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(String(20)))
    max_spice_level: Mapped[SmallInt | None]
    delivery_address: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(100))
    # Decimal degrees, like the restaurants, so that distances can be calculated.
    latitude: Mapped[float | None] = mapped_column(Double)
    longitude: Mapped[float | None] = mapped_column(Double)
    budget: Mapped[Money | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        _not_blank("id"),
        _not_blank("name"),
        CheckConstraint("lat BETWEEN -90 AND 90", name="lat_range"),
        CheckConstraint("lng BETWEEN -180 AND 180", name="lng_range"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="price_band_range"),
        CheckConstraint(
            "open_hours ~ '^([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]$'",
            name="open_hours_format",
        ),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(20), primary_key=True)  # Dataset ID, e.g. R001.
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    cuisine: Mapped[str] = mapped_column(String(100))
    # Untrusted: some descriptions contain prompt injections. Never treat as instructions.
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    rating: Mapped[Rating]
    open_hours: Mapped[str] = mapped_column(String(11))  # May pass midnight: 18:00-02:00.
    is_open: Mapped[bool]
    price_band: Mapped[SmallInt]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        _not_blank("id"),
        _not_blank("name"),
        _one_of("veg_type", VegType),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="jain_is_veg"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_level_range"),
        _known_allergens(),
        _positive_money("price"),
        CheckConstraint("prep_minutes > 0", name="prep_minutes_positive"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        # Restaurant first, so this also serves as the index for loading a menu.
        UniqueConstraint("restaurant_id", "id"),
    )

    id: Mapped[str] = mapped_column(String(20), primary_key=True)  # Dataset ID, e.g. D0001.
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str] = mapped_column(String(200))  # Not unique, even within a restaurant.
    veg_type: Mapped[VegType] = mapped_column(_enum(VegType))
    jain_friendly: Mapped[bool]
    spice_level: Mapped[SmallInt]
    allergens: Mapped[Allergens]
    price: Mapped[Money]
    prep_minutes: Mapped[SmallInt]
    rating: Mapped[Rating]


class Cart(Base):
    """A user's current cart. All of its items come from one restaurant.

    To switch restaurant, delete the items and flush before changing restaurant_id.
    """

    __tablename__ = "carts"
    __table_args__ = (UniqueConstraint("restaurant_id", "id"),)

    id: Mapped[UuidKey]
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    # Goes up by one whenever the items change, and never goes back, not even when the cart
    # is cleared. A confirmation for an older version is therefore out of date.
    version: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    items: Mapped[list["CartItem"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_items_cart",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_items_dish",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    cart_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(20), primary_key=True, index=True)
    restaurant_id: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[SmallInt]


class Order(Base):
    """A confirmed order from one restaurant.

    The details are copies, so later changes to the profile or the catalog do not alter
    them. Triggers in the migrations reject updates to them, changes to the items, and
    status changes that are not steps of the lifecycle.
    """

    __tablename__ = "orders"
    __table_args__ = (
        # No order can exist without a confirmation by the same user for the same amount.
        ForeignKeyConstraint(
            ["confirmation_id", "user_id", "total_amount"],
            [
                "order_confirmations.id",
                "order_confirmations.user_id",
                "order_confirmations.amount",
            ],
            name="fk_orders_confirmation",
        ),
        _one_of("status", OrderStatus),
        _positive_money("total_amount"),
        _not_blank("delivery_address"),
        CheckConstraint("delivery_latitude BETWEEN -90 AND 90", name="delivery_latitude_range"),
        CheckConstraint(
            "delivery_longitude BETWEEN -180 AND 180", name="delivery_longitude_range"
        ),
        CheckConstraint("eta_minutes > 0", name="eta_minutes_positive"),
        # The migration also adds times_match_status and times_in_order.
        CheckConstraint(
            "(status IN ('delivered', 'cancelled')) = (next_step_at IS NULL)",
            name="next_step_unless_final",
        ),
        Index(
            "ix_orders_next_step_at",
            "next_step_at",
            postgresql_where=text("next_step_at IS NOT NULL"),
        ),
        UniqueConstraint("restaurant_id", "id"),
        Index("ix_orders_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[UuidKey]
    # No cascade: a user with orders cannot be deleted by accident.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # Unique, so a confirmation can never place two orders.
    confirmation_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    restaurant_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[OrderStatus] = mapped_column(
        _enum(OrderStatus),
        default=OrderStatus.PLACED,
        server_default=OrderStatus.PLACED.value,
    )
    total_amount: Mapped[Money]
    delivery_address: Mapped[str] = mapped_column(String(300))
    delivery_city: Mapped[str] = mapped_column(String(100))
    delivery_latitude: Mapped[float] = mapped_column(Double)
    delivery_longitude: Mapped[float] = mapped_column(Double)
    eta_minutes: Mapped[int]
    created_at: Mapped[CreatedAt]  # Also the time it was placed.
    accepted_at: Mapped[Timestamp | None]
    preparing_at: Mapped[Timestamp | None]
    out_for_delivery_at: Mapped[Timestamp | None]
    delivered_at: Mapped[Timestamp | None]
    cancelled_at: Mapped[Timestamp | None]
    # When the simulator should move the order on. NULL once it is delivered or cancelled.
    next_step_at: Mapped[Timestamp | None] = mapped_column(server_default=func.now())
    updated_at: Mapped[UpdatedAt]

    items: Mapped[list["OrderItem"]] = relationship()


class OrderItem(Base):
    """A dish as ordered. The name and price are copies, so menu changes do not alter it."""

    __tablename__ = "order_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "restaurant_id"],
            ["orders.id", "orders.restaurant_id"],
            name="fk_order_items_order",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_order_items_dish",
        ),
        _not_blank("dish_name"),
        _positive_money("unit_price"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(20), primary_key=True, index=True)
    restaurant_id: Mapped[str] = mapped_column(String(20))
    dish_name: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[Money]
    quantity: Mapped[SmallInt]


class OrderConfirmation(Base):
    """A preview that its user can approve once, within five minutes.

    An expensive order needs two confirmations, and the second refers to the first.
    """

    __tablename__ = "order_confirmations"
    __table_args__ = (
        UniqueConstraint("id", "user_id", "amount"),
        ForeignKeyConstraint(
            ["first_confirmation_id", "user_id", "amount"],
            [
                "order_confirmations.id",
                "order_confirmations.user_id",
                "order_confirmations.amount",
            ],
            name="fk_order_confirmations_first",
        ),
        _positive_money("amount"),
        CheckConstraint(
            "expires_at > created_at AND expires_at <= created_at + interval '5 minutes'",
            name="expires_within_5_minutes",
        ),
        CheckConstraint("used_at >= created_at AND used_at < expires_at", name="used_in_time"),
    )

    id: Mapped[UuidKey]
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    first_confirmation_id: Mapped[uuid.UUID | None] = mapped_column(unique=True)
    cart_version: Mapped[int]
    amount: Mapped[Money]
    eta_minutes: Mapped[int]
    # The restaurant, items, prices, delivery location, diet and allergens that were shown.
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[Timestamp]
    used_at: Mapped[Timestamp | None]
