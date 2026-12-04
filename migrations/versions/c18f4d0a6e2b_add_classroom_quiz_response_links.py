"""add classroom quiz response links and answer idempotency

Revision ID: c18f4d0a6e2b
Revises: 1057ba0b2ceb
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c18f4d0a6e2b"
down_revision: str | Sequence[str] | None = "1057ba0b2ceb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "classroom_messages",
        sa.Column("reply_to_message_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_classroom_messages_reply_to_message_id",
        "classroom_messages",
        "classroom_messages",
        ["reply_to_message_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_classroom_messages_reply_to_message_id",
        "classroom_messages",
        ["reply_to_message_id"],
    )
    op.create_index(
        "ix_classroom_mcqs_message_id",
        "classroom_mcqs",
        ["message_id"],
    )
    op.add_column(
        "classroom_mcq_answers",
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
    )
    op.create_unique_constraint(
        "uq_classroom_mcq_answers_mcq_student",
        "classroom_mcq_answers",
        ["mcq_id", "student_id"],
    )
    op.create_unique_constraint(
        "uq_classroom_mcq_answers_student_idempotency",
        "classroom_mcq_answers",
        ["student_id", "idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_classroom_mcq_answers_student_idempotency",
        "classroom_mcq_answers",
        type_="unique",
    )
    op.drop_constraint(
        "uq_classroom_mcq_answers_mcq_student",
        "classroom_mcq_answers",
        type_="unique",
    )
    op.drop_column("classroom_mcq_answers", "idempotency_key")
    op.drop_index("ix_classroom_mcqs_message_id", table_name="classroom_mcqs")
    op.drop_index(
        "ix_classroom_messages_reply_to_message_id",
        table_name="classroom_messages",
    )
    op.drop_constraint(
        "fk_classroom_messages_reply_to_message_id",
        "classroom_messages",
        type_="foreignkey",
    )
    op.drop_column("classroom_messages", "reply_to_message_id")
