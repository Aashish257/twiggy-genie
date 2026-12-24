"""create core tables

Revision ID: 3f01230e9775
Revises:
Create Date: 2026-12-24 13:34:07.028397
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '3f01230e9775'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('restaurants',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('city', sa.String(length=100), nullable=False),
    sa.Column('cuisine', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('lat', sa.Double(), nullable=False),
    sa.Column('lng', sa.Double(), nullable=False),
    sa.Column('rating', sa.Numeric(precision=2, scale=1), nullable=False),
    sa.Column('open_hours', sa.String(length=11), nullable=False),
    sa.Column('is_open', sa.Boolean(), nullable=False),
    sa.Column('price_band', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint("btrim(id) <> ''", name=op.f('ck_restaurants_id_not_blank')),
    sa.CheckConstraint("btrim(name) <> ''", name=op.f('ck_restaurants_name_not_blank')),
    sa.CheckConstraint("open_hours ~ '^([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]$'", name=op.f('ck_restaurants_open_hours_format')),
    sa.CheckConstraint('lat BETWEEN -90 AND 90', name=op.f('ck_restaurants_lat_range')),
    sa.CheckConstraint('lng BETWEEN -180 AND 180', name=op.f('ck_restaurants_lng_range')),
    sa.CheckConstraint('price_band BETWEEN 1 AND 4', name=op.f('ck_restaurants_price_band_range')),
    sa.CheckConstraint('rating BETWEEN 0 AND 5', name=op.f('ck_restaurants_rating_range')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_restaurants'))
    )
    op.create_index('ix_restaurants_city_cuisine', 'restaurants', ['city', 'cuisine'], unique=False)
    op.create_table('users',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("btrim(email) <> ''", name=op.f('ck_users_email_not_blank')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users'))
    )
    op.create_index('uq_users_email_lower', 'users', [sa.literal_column('lower(email)')], unique=True)
    op.create_table('carts',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('restaurant_id', sa.String(length=20), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], name=op.f('fk_carts_restaurant_id_restaurants')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_carts_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_carts')),
    sa.UniqueConstraint('restaurant_id', 'id', name=op.f('uq_carts_restaurant_id_id')),
    sa.UniqueConstraint('user_id', name=op.f('uq_carts_user_id'))
    )
    op.create_table('dishes',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('restaurant_id', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('veg_type', sa.Enum('veg', 'egg', 'nonveg', name='vegtype', native_enum=False, length=30), nullable=False),
    sa.Column('jain_friendly', sa.Boolean(), nullable=False),
    sa.Column('spice_level', sa.SmallInteger(), nullable=False),
    sa.Column('allergens', sa.ARRAY(sa.String(length=20)), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('prep_minutes', sa.SmallInteger(), nullable=False),
    sa.Column('rating', sa.Numeric(precision=2, scale=1), nullable=False),
    sa.CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name=op.f('ck_dishes_jain_is_veg')),
    sa.CheckConstraint("allergens <@ ARRAY['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']::varchar[]", name=op.f('ck_dishes_allergens_valid')),
    sa.CheckConstraint("btrim(id) <> ''", name=op.f('ck_dishes_id_not_blank')),
    sa.CheckConstraint("btrim(name) <> ''", name=op.f('ck_dishes_name_not_blank')),
    sa.CheckConstraint("price > 0 AND price <> 'NaN'", name=op.f('ck_dishes_price_positive')),
    sa.CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name=op.f('ck_dishes_veg_type_valid')),
    sa.CheckConstraint('prep_minutes > 0', name=op.f('ck_dishes_prep_minutes_positive')),
    sa.CheckConstraint('rating BETWEEN 0 AND 5', name=op.f('ck_dishes_rating_range')),
    sa.CheckConstraint('spice_level BETWEEN 0 AND 5', name=op.f('ck_dishes_spice_level_range')),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], name=op.f('fk_dishes_restaurant_id_restaurants')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dishes')),
    sa.UniqueConstraint('restaurant_id', 'id', name=op.f('uq_dishes_restaurant_id_id'))
    )
    op.create_table('orders',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('restaurant_id', sa.String(length=20), nullable=False),
    sa.Column('status', sa.Enum('pending_confirmation', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled', name='orderstatus', native_enum=False, length=30), server_default='pending_confirmation', nullable=False),
    sa.Column('total_amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("CASE status WHEN 'pending_confirmation' THEN confirmed_at IS NULL WHEN 'cancelled' THEN true ELSE confirmed_at IS NOT NULL END", name=op.f('ck_orders_confirmed_before_progress')),
    sa.CheckConstraint("status IN ('pending_confirmation', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')", name=op.f('ck_orders_status_valid')),
    sa.CheckConstraint("total_amount > 0 AND total_amount <> 'NaN'", name=op.f('ck_orders_total_amount_positive')),
    sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], name=op.f('fk_orders_restaurant_id_restaurants')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_orders_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_orders')),
    sa.UniqueConstraint('restaurant_id', 'id', name=op.f('uq_orders_restaurant_id_id')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_orders_user_id_id'))
    )
    op.create_index('ix_orders_user_id_created_at', 'orders', ['user_id', 'created_at'], unique=False)
    op.create_table('profiles',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('diet', sa.Enum('veg', 'jain', 'eggetarian', 'nonveg', name='diet', native_enum=False, length=30), nullable=False),
    sa.Column('allergens', sa.ARRAY(sa.String(length=20)), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('max_spice_level', sa.SmallInteger(), nullable=True),
    sa.Column('city', sa.String(length=100), nullable=True),
    sa.Column('budget', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("allergens <@ ARRAY['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']::varchar[]", name=op.f('ck_profiles_allergens_valid')),
    sa.CheckConstraint("budget > 0 AND budget <> 'NaN'", name=op.f('ck_profiles_budget_positive')),
    sa.CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name=op.f('ck_profiles_diet_valid')),
    sa.CheckConstraint('max_spice_level BETWEEN 0 AND 5', name=op.f('ck_profiles_max_spice_level_range')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_profiles_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_profiles'))
    )
    op.create_table('cart_items',
    sa.Column('cart_id', sa.Uuid(), nullable=False),
    sa.Column('dish_id', sa.String(length=20), nullable=False),
    sa.Column('restaurant_id', sa.String(length=20), nullable=False),
    sa.Column('quantity', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_cart_items_quantity_positive')),
    sa.ForeignKeyConstraint(['cart_id', 'restaurant_id'], ['carts.id', 'carts.restaurant_id'], name='fk_cart_items_cart', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['dish_id', 'restaurant_id'], ['dishes.id', 'dishes.restaurant_id'], name='fk_cart_items_dish'),
    sa.PrimaryKeyConstraint('cart_id', 'dish_id', name=op.f('pk_cart_items'))
    )
    op.create_index(op.f('ix_cart_items_dish_id'), 'cart_items', ['dish_id'], unique=False)
    op.create_table('order_confirmations',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('status', sa.Enum('pending', 'confirmed', 'rejected', 'expired', name='confirmationstatus', native_enum=False, length=30), server_default='pending', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("(status = 'pending') = (resolved_at IS NULL)", name=op.f('ck_order_confirmations_resolved_unless_pending')),
    sa.CheckConstraint("amount > 0 AND amount <> 'NaN'", name=op.f('ck_order_confirmations_amount_positive')),
    sa.CheckConstraint("status <> 'confirmed' OR resolved_at < expires_at", name=op.f('ck_order_confirmations_confirmed_before_expiry')),
    sa.CheckConstraint("status IN ('pending', 'confirmed', 'rejected', 'expired')", name=op.f('ck_order_confirmations_status_valid')),
    sa.CheckConstraint('expires_at > created_at', name=op.f('ck_order_confirmations_expires_after_creation')),
    sa.CheckConstraint("expires_at < 'infinity'", name=op.f('ck_order_confirmations_expires_eventually')),
    sa.CheckConstraint('resolved_at >= created_at', name=op.f('ck_order_confirmations_resolved_after_creation')),
    sa.ForeignKeyConstraint(['order_id', 'user_id'], ['orders.id', 'orders.user_id'], name='fk_order_confirmations_order_owner'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_confirmations'))
    )
    op.create_index('ix_order_confirmations_order_id', 'order_confirmations', ['order_id'], unique=False)
    op.create_index('uq_order_confirmations_one_pending', 'order_confirmations', ['order_id'], unique=True, postgresql_where=sa.text("status = 'pending'"))
    op.create_table('order_items',
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('dish_id', sa.String(length=20), nullable=False),
    sa.Column('restaurant_id', sa.String(length=20), nullable=False),
    sa.Column('dish_name', sa.String(length=200), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('quantity', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint("btrim(dish_name) <> ''", name=op.f('ck_order_items_dish_name_not_blank')),
    sa.CheckConstraint("unit_price > 0 AND unit_price <> 'NaN'", name=op.f('ck_order_items_unit_price_positive')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_order_items_quantity_positive')),
    sa.ForeignKeyConstraint(['dish_id', 'restaurant_id'], ['dishes.id', 'dishes.restaurant_id'], name='fk_order_items_dish'),
    sa.ForeignKeyConstraint(['order_id', 'restaurant_id'], ['orders.id', 'orders.restaurant_id'], name='fk_order_items_order'),
    sa.PrimaryKeyConstraint('order_id', 'dish_id', name=op.f('pk_order_items'))
    )
    op.create_index(op.f('ix_order_items_dish_id'), 'order_items', ['dish_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_order_items_dish_id'), table_name='order_items')
    op.drop_table('order_items')
    op.drop_index('uq_order_confirmations_one_pending', table_name='order_confirmations', postgresql_where=sa.text("status = 'pending'"))
    op.drop_index('ix_order_confirmations_order_id', table_name='order_confirmations')
    op.drop_table('order_confirmations')
    op.drop_index(op.f('ix_cart_items_dish_id'), table_name='cart_items')
    op.drop_table('cart_items')
    op.drop_table('profiles')
    op.drop_index('ix_orders_user_id_created_at', table_name='orders')
    op.drop_table('orders')
    op.drop_table('dishes')
    op.drop_table('carts')
    op.drop_index('uq_users_email_lower', table_name='users')
    op.drop_table('users')
    op.drop_index('ix_restaurants_city_cuisine', table_name='restaurants')
    op.drop_table('restaurants')
