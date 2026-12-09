from datetime import UTC, date, datetime, time
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.models.identity import User
from gurukul_be.models.planner import PlannerCalendarEntry
from gurukul_be.schemas.planner import (
    PlannerCalendarEntryCreate,
    PlannerCalendarEntryData,
    PlannerTaskCreate,
    PlannerTaskUpdate,
)
from gurukul_be.services.planner import (
    create_calendar_entry,
    create_task,
    list_calendar_entries,
    list_tasks,
    update_task,
)


@pytest.mark.asyncio
async def test_create_task_is_owned_by_authenticated_student_and_normalizes_title() -> None:
    student_id = uuid4()
    session_db = SimpleNamespace(
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    task = await create_task(
        cast(AsyncSession, session_db),
        User(id=student_id),
        PlannerTaskCreate(title="  Finish algebra homework  "),
    )

    assert task.student_id == student_id
    assert task.title == "Finish algebra homework"
    assert task.is_completed is False
    session_db.commit.assert_awaited_once()
    session_db.refresh.assert_awaited_once_with(task)


@pytest.mark.asyncio
async def test_list_tasks_filters_for_student_and_completion_state() -> None:
    student_id = uuid4()
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=list)
            )
        )
    )

    tasks = await list_tasks(
        cast(AsyncSession, session_db),
        student_id,
        "completed",
    )

    query = session_db.execute.call_args.args[0]
    query_text = str(query)
    assert tasks == []
    assert "planner_tasks.student_id" in query_text
    assert "planner_tasks.is_completed IS true" in query_text


@pytest.mark.asyncio
async def test_update_task_only_finds_tasks_owned_by_student() -> None:
    student_id = uuid4()
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(scalar_one_or_none=lambda: None)
        ),
        commit=AsyncMock(),
    )

    updated = await update_task(
        cast(AsyncSession, session_db),
        student_id,
        uuid4(),
        PlannerTaskUpdate(is_completed=True),
    )

    query_text = str(session_db.execute.call_args.args[0])
    assert updated is None
    assert "planner_tasks.student_id" in query_text
    session_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_calendar_entry_keeps_local_date_and_optional_time() -> None:
    student_id = uuid4()

    async def refresh(entry: PlannerCalendarEntry) -> None:
        entry.id = uuid4()
        entry.created_at = datetime.now(UTC)
        entry.updated_at = entry.created_at

    session_db = SimpleNamespace(
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(side_effect=refresh),
    )
    request = PlannerCalendarEntryCreate(
        type="test",
        name="Math test",
        date=date(2026, 12, 19),
        time=time(15, 30),
        note="Chapter 3",
    )

    entry = await create_calendar_entry(
        cast(AsyncSession, session_db),
        User(id=student_id),
        request,
    )
    response_data = PlannerCalendarEntryData.model_validate(entry)

    assert entry.student_id == student_id
    assert response_data.type == "test"
    assert response_data.date == date(2026, 12, 19)
    assert response_data.time == time(15, 30)
    assert response_data.note == "Chapter 3"
    session_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_calendar_list_filters_by_student_and_inclusive_date_range() -> None:
    student_id = uuid4()
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=list)
            )
        )
    )

    entries = await list_calendar_entries(
        cast(AsyncSession, session_db),
        student_id,
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    query_text = str(session_db.execute.call_args.args[0])
    assert entries == []
    assert "planner_calendar_entries.student_id" in query_text
    assert "planner_calendar_entries.event_date >=" in query_text
    assert "planner_calendar_entries.event_date <=" in query_text


def test_calendar_entry_rejects_unsupported_types_and_blank_names() -> None:
    with pytest.raises(ValidationError):
        PlannerCalendarEntryCreate(
            type="meeting",
            name="School event",
            date=date(2026, 12, 19),
        )

    with pytest.raises(ValidationError):
        PlannerCalendarEntryCreate(
            type="event",
            name="   ",
            date=date(2026, 12, 19),
        )
