from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.models.identity import User
from gurukul_be.models.planner import PlannerCalendarEntry, PlannerTask
from gurukul_be.schemas.planner import (
    PlannerCalendarEntryCreate,
    PlannerTaskCreate,
    PlannerTaskUpdate,
)


async def create_task(
    session: AsyncSession,
    student: User,
    request: PlannerTaskCreate,
) -> PlannerTask:
    task = PlannerTask(
        student_id=student.id,
        title=request.title,
        is_completed=False,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def list_tasks(
    session: AsyncSession,
    student_id: UUID,
    status_filter: str,
) -> list[PlannerTask]:
    statement = select(PlannerTask).where(PlannerTask.student_id == student_id)
    if status_filter == "active":
        statement = statement.where(PlannerTask.is_completed.is_(False))
    elif status_filter == "completed":
        statement = statement.where(PlannerTask.is_completed.is_(True))
    statement = statement.order_by(
        PlannerTask.is_completed.asc(),
        PlannerTask.created_at.desc(),
    )
    result = await session.execute(statement)
    return list(result.scalars().all())


async def update_task(
    session: AsyncSession,
    student_id: UUID,
    task_id: UUID,
    request: PlannerTaskUpdate,
) -> PlannerTask | None:
    result = await session.execute(
        select(PlannerTask).where(
            PlannerTask.id == task_id,
            PlannerTask.student_id == student_id,
        )
    )
    task = result.scalar_one_or_none()
    if task is None:
        return None

    for field, value in request.model_dump(exclude_unset=True).items():
        setattr(task, field, value)
    await session.commit()
    await session.refresh(task)
    return task


async def delete_task(
    session: AsyncSession,
    student_id: UUID,
    task_id: UUID,
) -> bool:
    result = await session.execute(
        select(PlannerTask).where(
            PlannerTask.id == task_id,
            PlannerTask.student_id == student_id,
        )
    )
    task = result.scalar_one_or_none()
    if task is None:
        return False
    await session.delete(task)
    await session.commit()
    return True


async def create_calendar_entry(
    session: AsyncSession,
    student: User,
    request: PlannerCalendarEntryCreate,
) -> PlannerCalendarEntry:
    entry = PlannerCalendarEntry(
        student_id=student.id,
        type=request.type,
        name=request.name,
        event_date=request.date,
        event_time=request.time,
        note=request.note,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    return entry


async def list_calendar_entries(
    session: AsyncSession,
    student_id: UUID,
    start_date: date | None,
    end_date: date | None,
) -> list[PlannerCalendarEntry]:
    statement = select(PlannerCalendarEntry).where(
        PlannerCalendarEntry.student_id == student_id
    )
    if start_date is not None and end_date is not None:
        statement = statement.where(
            PlannerCalendarEntry.event_date >= start_date,
            PlannerCalendarEntry.event_date <= end_date,
        )
    statement = statement.order_by(
        PlannerCalendarEntry.event_date.asc(),
        PlannerCalendarEntry.event_time.asc().nulls_last(),
        PlannerCalendarEntry.created_at.asc(),
    )
    result = await session.execute(statement)
    return list(result.scalars().all())
