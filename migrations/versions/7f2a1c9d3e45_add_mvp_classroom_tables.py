"""add MVP Mathematics classroom tables

Revision ID: 7f2a1c9d3e45
Revises: 6bc7e9354f21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7f2a1c9d3e45"
down_revision: str | Sequence[str] | None = "6bc7e9354f21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "classroom_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(50), nullable=False),
        sa.Column("grade_level", sa.String(40), nullable=False),
        sa.Column("teacher_name", sa.String(100), nullable=False),
        sa.Column("lesson_topic", sa.String(200), nullable=False),
        sa.Column("lesson_position", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_classroom_sessions_student_id", "classroom_sessions", ["student_id"])

    op.create_table(
        "classroom_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["classroom_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_classroom_messages_session_id", "classroom_messages", ["session_id"])

    op.create_table(
        "classroom_mcqs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("options", sa.Text(), nullable=False),
        sa.Column("correct_option_id", sa.String(10), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["classroom_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["classroom_messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_classroom_mcqs_session_id", "classroom_mcqs", ["session_id"])

    op.create_table(
        "classroom_mcq_answers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("mcq_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("selected_option_id", sa.String(10), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["mcq_id"], ["classroom_mcqs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_classroom_mcq_answers_mcq_id", "classroom_mcq_answers", ["mcq_id"])


def downgrade() -> None:
    op.drop_index("ix_classroom_mcq_answers_mcq_id", table_name="classroom_mcq_answers")
    op.drop_table("classroom_mcq_answers")
    op.drop_index("ix_classroom_mcqs_session_id", table_name="classroom_mcqs")
    op.drop_table("classroom_mcqs")
    op.drop_index("ix_classroom_messages_session_id", table_name="classroom_messages")
    op.drop_table("classroom_messages")
    op.drop_index("ix_classroom_sessions_student_id", table_name="classroom_sessions")
    op.drop_table("classroom_sessions")
