"""allow quiz attempts to contain one through ten questions

Revision ID: e67f2a9c104d
Revises: d91e5a80c4b2
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e67f2a9c104d"
down_revision: str | Sequence[str] | None = "d91e5a80c4b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_practice_count", "practice_attempts", type_="check")
    op.create_check_constraint(
        "ck_practice_count",
        "practice_attempts",
        "question_count BETWEEN 1 AND 10",
    )


def downgrade() -> None:
    connection = op.get_bind()
    invalid_count = connection.scalar(
        sa.text(
            "SELECT count(*) FROM practice_attempts "
            "WHERE question_count < 4 OR question_count > 5"
        )
    )
    if invalid_count:
        raise RuntimeError(
            "Cannot restore the four-or-five-question limit while attempts "
            "outside that range exist."
        )
    op.drop_constraint("ck_practice_count", "practice_attempts", type_="check")
    op.create_check_constraint(
        "ck_practice_count",
        "practice_attempts",
        "question_count BETWEEN 4 AND 5",
    )
