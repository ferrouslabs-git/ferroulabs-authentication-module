"""merge_platform_roles_branch

Revision ID: 6fc74438bcb4
Revises: a2b3c4d5e6f7, c9d1e2f3a4b5
Create Date: 2026-05-04 21:51:31.960333

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6fc74438bcb4'
down_revision: Union[str, Sequence[str], None] = ('a2b3c4d5e6f7', 'c9d1e2f3a4b5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
