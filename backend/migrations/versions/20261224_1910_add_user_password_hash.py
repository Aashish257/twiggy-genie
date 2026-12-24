"""add user password hash

Revision ID: b9ac9d2b7f34
Revises: 3f01230e9775
Create Date: 2026-12-24 19:10:20.306126
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b9ac9d2b7f34'
down_revision: str | Sequence[str] | None = '3f01230e9775'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.create_check_constraint(
        op.f("ck_users_password_hash_is_argon2id"),
        "users",
        "starts_with(password_hash, '$argon2id$')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_password_hash_is_argon2id"), "users", type_="check")
    op.drop_column("users", "password_hash")
