"""add English subject and teacher"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b85c17a392"
down_revision: str | None = "c6e5a71d9b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO subjects "
            "(id, slug, name, description, status, display_order) VALUES "
            "('subject_english', 'english', 'English', "
            "'An encouraging, grade-appropriate English teacher for grades 1-10.', "
            "'published', 3)"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO teacher_bots "
            "(id, subject_id, slug, display_name, description, min_grade, "
            "max_grade, supported_languages, capabilities, prompt_policy_version, "
            "retrieval_policy_version, model_policy_version, status) VALUES "
            "('teacher_english', 'subject_english', 'english-teacher', "
            "'English Teacher', "
            "'An encouraging, age-appropriate English teacher grounded in the English curriculum.', "
            "1, 10, CAST('[\"en\"]' AS JSON), CAST('[\"text_chat\"]' AS JSON), "
            "'english-1', '2', 'tutoring_standard', 'enabled')"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM teacher_bots WHERE id = 'teacher_english'"))
    op.execute(sa.text("DELETE FROM subjects WHERE id = 'subject_english'"))
