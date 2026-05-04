"""add signup module and language columns to users

Revision ID: c9d1e2f3a4b5
Revises: b1c2d3e4f5a6
Create Date: 2026-05-04 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "c9d1e2f3a4b5"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add user signup attribution and language preference fields."""
    op.add_column("users", sa.Column("signup_module", sa.String(length=50), nullable=True))
    op.add_column(
        "users",
        sa.Column("language", sa.String(length=10), nullable=False, server_default="en-US"),
    )
    op.create_index("ix_users_signup_module", "users", ["signup_module"], unique=False)


def downgrade() -> None:
    """Remove user signup attribution and language preference fields."""
    op.drop_index("ix_users_signup_module", table_name="users")
    op.drop_column("users", "language")
    op.drop_column("users", "signup_module")
