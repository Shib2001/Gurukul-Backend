from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CurrentLessonData(BaseModel):
    session_id: UUID
    subject_slug: str
    subject_name: str
    lesson_topic: str
    lesson_position: int
    summary: str
    learned_at: datetime


class MarkPointData(BaseModel):
    period_start: date
    label: str
    marks: int | None = Field(default=None, ge=0, le=100)
    assessment_count: int = Field(ge=0)


class SubjectMarksData(BaseModel):
    subject_slug: str
    subject_name: str
    points: list[MarkPointData]


class MarksAnalyticsData(BaseModel):
    period: Literal["weekly", "monthly"]
    subjects: list[SubjectMarksData]
    overall_average: int | None = Field(default=None, ge=0, le=100)
    overall_assessment_count: int = Field(ge=0)
