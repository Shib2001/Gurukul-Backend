"""add persistent public UUIDs to subjects

Revision ID: d91e5a80c4b2
Revises: c72013ab5d41
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d91e5a80c4b2"
down_revision: str | Sequence[str] | None = "c72013ab5d41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "subjects",
        sa.Column("public_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.execute(
        sa.text("UPDATE subjects SET public_id = gen_random_uuid()")
    )
    op.alter_column(
        "subjects",
        "public_id",
        existing_type=sa.Uuid(as_uuid=True),
        nullable=False,
        server_default=sa.text("gen_random_uuid()"),
    )
    op.create_unique_constraint("uq_subjects_public_id", "subjects", ["public_id"])


def downgrade() -> None:
    op.drop_constraint("uq_subjects_public_id", "subjects", type_="unique")
    op.drop_column("subjects", "public_id")
