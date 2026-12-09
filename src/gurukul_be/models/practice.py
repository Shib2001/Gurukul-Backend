import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from gurukul_be.db.base import Base


class PracticeAttempt(Base):
    __tablename__ = "practice_attempts"
    __table_args__ = (
        CheckConstraint(
            "question_count BETWEEN 1 AND 10",
            name="ck_practice_count",
        ),
        CheckConstraint(
            "duration_seconds > 0",
            name="ck_practice_duration",
        ),
        Index(
            "ix_practice_attempts_student_created",
            "student_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("subjects.id", ondelete="RESTRICT"),
        nullable=False,
    )
    grade_level: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[Literal["in_progress", "completed"]] = mapped_column(
        String(20), default="in_progress", server_default="in_progress", nullable=False
    )
    question_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_by_timeout: Mapped[bool] = mapped_column(
        default=False, server_default="false", nullable=False
    )
    retake_of_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("practice_attempts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PracticeQuestion(Base):
    __tablename__ = "practice_questions"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "position",
            name="uq_practice_questions_attempt_position",
        ),
        Index("ix_practice_questions_attempt", "attempt_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("practice_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[str] = mapped_column(Text, nullable=False)
    correct_option_id: Mapped[str] = mapped_column(String(10), nullable=False)
    hint: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    selected_option_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    is_correct: Mapped[bool | None] = mapped_column(nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
