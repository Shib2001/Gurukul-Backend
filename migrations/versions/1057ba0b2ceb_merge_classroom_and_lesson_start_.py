"""merge classroom and lesson start migrations

Revision ID: 1057ba0b2ceb
Revises: 2a7f1c90d4b3, 7f2a1c9d3e45
Create Date: 2026-12-01 10:11:23.072956

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1057ba0b2ceb'
down_revision: Union[str, Sequence[str], None] = ('2a7f1c90d4b3', '7f2a1c9d3e45')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
