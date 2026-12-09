from datetime import date as Date
from datetime import datetime
from datetime import time as Time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PlannerTaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("Task title cannot be blank")
        return title


class PlannerTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    is_completed: bool | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        title = value.strip()
        if not title:
            raise ValueError("Task title cannot be blank")
        return title

    @model_validator(mode="after")
    def validate_changes(self) -> "PlannerTaskUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide a task title or completion status to update")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("Task title cannot be null")
        if "is_completed" in self.model_fields_set and self.is_completed is None:
            raise ValueError("Task completion status cannot be null")
        return self


class PlannerTaskData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    is_completed: bool
    created_at: datetime
    updated_at: datetime


class PlannerCalendarEntryCreate(BaseModel):
    type: Literal["event", "test"]
    name: str = Field(min_length=1, max_length=200)
    date: Date
    time: Time | None = None
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("Calendar item name cannot be blank")
        return name

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        note = value.strip()
        return note or None


class PlannerCalendarEntryData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: Literal["event", "test"]
    name: str
    date: Date = Field(validation_alias="event_date")
    time: Time | None = Field(validation_alias="event_time")
    note: str | None
    created_at: datetime
    updated_at: datetime
