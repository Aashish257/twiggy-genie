"""add cart version

Revision ID: a83d5f20c6e1
Revises: 6e2a94c1d7f8
Create Date: 2026-12-25 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a83d5f20c6e1"
down_revision: str | Sequence[str] | None = "6e2a94c1d7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "carts", sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("carts", "version")
