"""add quiz timer and submission state

Revision ID: b42c719e50ad
Revises: e67f2a9c104d
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b42c719e50ad"
down_revision: str | Sequence[str] | None = "e67f2a9c104d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "practice_attempts",
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
    )
    op.add_column(
        "practice_attempts",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "practice_attempts",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "practice_attempts",
        sa.Column(
            "completed_by_timeout",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.execute(
        sa.text(
            "UPDATE practice_attempts "
            "SET duration_seconds = question_count * 60, "
            "started_at = created_at, "
            "expires_at = created_at + (question_count * INTERVAL '1 minute')"
        )
    )
    op.alter_column(
        "practice_attempts",
        "duration_seconds",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.alter_column(
        "practice_attempts",
        "started_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
    op.alter_column(
        "practice_attempts",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
    op.create_check_constraint(
        "ck_practice_duration",
        "practice_attempts",
        "duration_seconds > 0",
    )
    op.create_index(
        "ix_practice_attempts_expires_at",
        "practice_attempts",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_practice_attempts_expires_at", table_name="practice_attempts")
    op.drop_constraint("ck_practice_duration", "practice_attempts", type_="check")
    op.drop_column("practice_attempts", "completed_by_timeout")
    op.drop_column("practice_attempts", "expires_at")
    op.drop_column("practice_attempts", "started_at")
    op.drop_column("practice_attempts", "duration_seconds")
