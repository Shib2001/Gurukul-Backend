from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError


class PracticeAttemptCreate(BaseModel):
    subject_id: UUID
    grade_level: int = Field(ge=1, le=10)
    question_count: int = Field(default=5, ge=1, le=10)

    @field_validator("question_count", mode="before")
    @classmethod
    def validate_question_count(cls, value: object) -> object:
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and not 1 <= value <= 10
        ):
            raise PydanticCustomError(
                "question_count_out_of_range",
                "Choose a question count from 1 to 10.",
            )
        return value


class PracticeAttemptRetake(BaseModel):
    question_count: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question_count", mode="before")
    @classmethod
    def validate_question_count(cls, value: object) -> object:
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and not 1 <= value <= 10
        ):
            raise PydanticCustomError(
                "question_count_out_of_range",
                "Choose a question count from 1 to 10.",
            )
        return value


class PracticeAnswerCreate(BaseModel):
    question_id: UUID
    option_id: str = Field(min_length=1, max_length=10)


class PracticeOptionData(BaseModel):
    id: str
    text: str


class PracticeQuestionData(BaseModel):
    id: UUID
    position: int
    question: str
    options: list[PracticeOptionData]
    selected_option_id: str | None = None
    is_answered: bool


class PracticeAttemptData(BaseModel):
    id: UUID
    subject_id: UUID
    subject_name: str
    grade_level: int
    status: Literal["in_progress", "completed"]
    question_count: int
    answered_count: int
    score: int | None
    questions: list[PracticeQuestionData]


class PracticeAnswerData(BaseModel):
    attempt_id: UUID
    question_id: UUID
    is_answered: bool
    attempt_completed: bool
    answered_count: int
    question_count: int
    score: int | None = None


class PracticeQuestionResult(BaseModel):
    id: UUID
    position: int
    question: str
    options: list[PracticeOptionData]
    selected_option_id: str
    correct_option_id: str
    is_correct: bool
    explanation: str
    citations: list[dict[str, object]]


class PracticeResultsData(BaseModel):
    attempt_id: UUID
    subject_id: UUID
    subject_name: str
    grade_level: int
    status: Literal["in_progress", "completed"]
    score: int | None
    total_questions: int
    answered_count: int
    results: list[PracticeQuestionResult]


class PracticeHintData(BaseModel):
    attempt_id: UUID
    question_id: UUID
    hint: str


class PracticeRetakeData(BaseModel):
    previous_attempt_id: UUID
    attempt: PracticeAttemptData
