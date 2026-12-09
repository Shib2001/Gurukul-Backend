"""Domain models package."""

from gurukul_be.models.chat import (
    AIJobRun,
    Conversation,
    Message,
    Subject,
    TeacherBot,
)
from gurukul_be.models.classroom import (
    ClassroomMCQ,
    ClassroomMCQAnswer,
    ClassroomMessage,
    ClassroomSession,
)

# This imports those model classes from identity.py and makes them available through the package.
from gurukul_be.models.identity import (
    EmailVerificationChallenge,
    PasswordResetChallenge,
    RefreshToken,
    StudentProfile,
    User,
)
from gurukul_be.models.planner import PlannerCalendarEntry, PlannerTask
from gurukul_be.models.practice import PracticeAttempt, PracticeQuestion

# This import also loads the model definitions. That matters when a tool such as Alembic needs to discover the tables registered with SQLAlchemy.
__all__ = [
    "AIJobRun",
    "ClassroomMCQ",
    "ClassroomMCQAnswer",
    "ClassroomMessage",
    "ClassroomSession",
    "Conversation",
    "EmailVerificationChallenge",
    "Message",
    "PasswordResetChallenge",
    "PlannerCalendarEntry",
    "PlannerTask",
    "PracticeAttempt",
    "PracticeQuestion",
    "RefreshToken",
    "StudentProfile",
    "Subject",
    "TeacherBot",
    "User",
]
