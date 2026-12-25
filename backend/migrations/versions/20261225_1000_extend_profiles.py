"""extend profiles with a delivery location and allow incomplete profiles

Revision ID: 6e2a94c1d7f8
Revises: b9ac9d2b7f34
Create Date: 2026-12-25 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6e2a94c1d7f8"
down_revision: str | Sequence[str] | None = "b9ac9d2b7f34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = {
    "ck_profiles_delivery_address_not_blank": "btrim(delivery_address) <> ''",
    "ck_profiles_latitude_range": "latitude BETWEEN -90 AND 90",
    "ck_profiles_longitude_range": "longitude BETWEEN -180 AND 180",
    "ck_profiles_coordinates_together": "(latitude IS NULL) = (longitude IS NULL)",
}


def upgrade() -> None:
    op.alter_column("profiles", "diet", nullable=True)
    # NULL now means "not stated". Existing lists, including empty ones, are kept.
    op.alter_column("profiles", "allergens", nullable=True, server_default=None)
    op.add_column("profiles", sa.Column("delivery_address", sa.String(300), nullable=True))
    op.add_column("profiles", sa.Column("latitude", sa.Double(), nullable=True))
    op.add_column("profiles", sa.Column("longitude", sa.Double(), nullable=True))
    for name, condition in CHECKS.items():
        op.create_check_constraint(op.f(name), "profiles", condition)


def downgrade() -> None:
    # Fails if a profile has no diet or allergens. Filling in "no allergies" would be
    # dangerous, so decide what to do with those rows first.
    op.alter_column("profiles", "allergens", nullable=False, server_default=sa.text("'{}'"))
    op.alter_column("profiles", "diet", nullable=False)
    for name in CHECKS:
        op.drop_constraint(op.f(name), "profiles", type_="check")
    op.drop_column("profiles", "longitude")
    op.drop_column("profiles", "latitude")
    op.drop_column("profiles", "delivery_address")
