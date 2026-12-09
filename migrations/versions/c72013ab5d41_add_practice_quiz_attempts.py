"""add independent practice quiz attempts

Revision ID: c72013ab5d41
Revises: f842a6d9c317
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c72013ab5d41"
down_revision: str | Sequence[str] | None = "f842a6d9c317"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "practice_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.String(length=50), nullable=False),
        sa.Column("grade_level", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="in_progress",
            nullable=False,
        ),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("retake_of_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("grade_level BETWEEN 1 AND 10", name="ck_practice_grade"),
        sa.CheckConstraint("question_count BETWEEN 4 AND 5", name="ck_practice_count"),
        sa.CheckConstraint(
            "status IN ('in_progress', 'completed')",
            name="ck_practice_status",
        ),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["retake_of_id"],
            ["practice_attempts.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_practice_attempts_student_id",
        "practice_attempts",
        ["student_id"],
    )
    op.create_index(
        "ix_practice_attempts_student_created",
        "practice_attempts",
        ["student_id", "created_at"],
    )
    op.create_index(
        "ix_practice_attempts_retake_of_id",
        "practice_attempts",
        ["retake_of_id"],
    )
    op.create_table(
        "practice_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("options", sa.Text(), nullable=False),
        sa.Column("correct_option_id", sa.String(length=10), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("citations", sa.Text(), nullable=False),
        sa.Column("selected_option_id", sa.String(length=10), nullable=True),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["practice_attempts.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attempt_id",
            "position",
            name="uq_practice_questions_attempt_position",
        ),
    )
    op.create_index(
        "ix_practice_questions_attempt",
        "practice_questions",
        ["attempt_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_practice_questions_attempt", table_name="practice_questions")
    op.drop_table("practice_questions")
    op.drop_index(
        "ix_practice_attempts_retake_of_id",
        table_name="practice_attempts",
    )
    op.drop_index(
        "ix_practice_attempts_student_created",
        table_name="practice_attempts",
    )
    op.drop_index("ix_practice_attempts_student_id", table_name="practice_attempts")
    op.drop_table("practice_attempts")
