"""persist classroom interruption and resume state

Revision ID: d6f04e28b913
Revises: c18f4d0a6e2b
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6f04e28b913"
down_revision: str | Sequence[str] | None = "c18f4d0a6e2b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "classroom_sessions",
        sa.Column(
            "interaction_state",
            sa.String(length=30),
            server_default="lesson",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("classroom_sessions", "interaction_state")
