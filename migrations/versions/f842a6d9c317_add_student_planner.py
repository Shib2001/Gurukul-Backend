"""add student planner tasks and calendar entries

Revision ID: f842a6d9c317
Revises: d6f04e28b913
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f842a6d9c317"
down_revision: str | Sequence[str] | None = "d6f04e28b913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "planner_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "is_completed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_planner_tasks_student_id",
        "planner_tasks",
        ["student_id"],
    )
    op.create_index(
        "ix_planner_tasks_student_completed",
        "planner_tasks",
        ["student_id", "is_completed"],
    )
    op.create_table(
        "planner_calendar_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=10), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("event_time", sa.Time(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("type IN ('event', 'test')", name="ck_planner_calendar_type"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_planner_calendar_entries_student_id",
        "planner_calendar_entries",
        ["student_id"],
    )
    op.create_index(
        "ix_planner_calendar_student_date",
        "planner_calendar_entries",
        ["student_id", "event_date"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_planner_calendar_student_date",
        table_name="planner_calendar_entries",
    )
    op.drop_index(
        "ix_planner_calendar_entries_student_id",
        table_name="planner_calendar_entries",
    )
    op.drop_table("planner_calendar_entries")
    op.drop_index("ix_planner_tasks_student_completed", table_name="planner_tasks")
    op.drop_index("ix_planner_tasks_student_id", table_name="planner_tasks")
    op.drop_table("planner_tasks")
