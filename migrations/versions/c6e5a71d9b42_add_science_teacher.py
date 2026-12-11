"""add Science subject and teacher"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c6e5a71d9b42"
down_revision: str | None = "b42c719e50ad"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO subjects "
            "(id, slug, name, description, status, display_order) VALUES "
            "('subject_science', 'science', 'Science', "
            "'A curious, grade-appropriate Science teacher for grades 1-10.', "
            "'published', 2)"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO teacher_bots "
            "(id, subject_id, slug, display_name, description, min_grade, "
            "max_grade, supported_languages, capabilities, prompt_policy_version, "
            "retrieval_policy_version, model_policy_version, status) VALUES "
            "('teacher_science', 'subject_science', 'science-teacher', "
            "'Science Teacher', "
            "'A curious, age-appropriate Science teacher grounded in the Science curriculum.', "
            "1, 10, CAST('[\"en\"]' AS JSON), CAST('[\"text_chat\"]' AS JSON), "
            "'science-1', '2', 'tutoring_standard', 'enabled')"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM teacher_bots WHERE id = 'teacher_science'")
    )
    op.execute(sa.text("DELETE FROM subjects WHERE id = 'subject_science'"))
