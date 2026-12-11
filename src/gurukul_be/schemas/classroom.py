from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ClassroomSessionCreateRequest(BaseModel):
    subject: Literal["Mathematics", "Science", "English"] = "Mathematics"
    grade_level: str = Field(pattern=r"^(?:[1-9]|10)$")


class ClassroomCatalogSubject(BaseModel):
    subject: Literal["Mathematics", "Science", "English"]
    teacher_name: str


class ClassroomCatalogData(BaseModel):
    subject: Literal["Mathematics"]
    teacher_name: str
    subjects: list[ClassroomCatalogSubject]


class ClassroomCitation(BaseModel):
    source_id: str | None = None
    document_id: str
    document_title: str
    page_number: int | None = None
    excerpt: str | None = None
    lesson_title: str | None = None


class ClassroomMCQOption(BaseModel):
    id: str
    text: str


class ClassroomMCQData(BaseModel):
    id: UUID
    question: str
    options: list[ClassroomMCQOption]
    status: Literal["pending", "answered"]
    selected_option_id: str | None = None
    is_correct: bool | None = None


class ClassroomMessageData(BaseModel):
    id: UUID
    role: Literal["student", "teacher"]
    content: str
    citations: list[ClassroomCitation] = []
    mcqs: list[ClassroomMCQData] = Field(default_factory=list)
    lesson_topic: str
    lesson_position: int


class ClassroomSessionData(BaseModel):
    id: UUID
    subject: str
    grade_level: str
    teacher_name: str
    lesson_topic: str
    lesson_position: int
    interaction_state: Literal["lesson", "awaiting_resume"] = "lesson"
    status: str


class CreateMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=100)


class SubmitMCQRequest(BaseModel):
    option_id: str = Field(min_length=1, max_length=10)
    idempotency_key: str = Field(min_length=8, max_length=100)


class SubmitMCQData(BaseModel):
    mcq_id: UUID
    is_correct: bool
    selected_option_id: str
    explanation: str
    quiz_completed: bool
    correct_answers: int = Field(ge=0)
    total_questions: int = Field(ge=1)
    next_lesson_topic: str
    next_lesson_position: int
