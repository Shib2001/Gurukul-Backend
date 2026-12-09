from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.models.identity import User
from gurukul_be.schemas.common import ApiResponse
from gurukul_be.schemas.planner import (
    PlannerCalendarEntryCreate,
    PlannerCalendarEntryData,
    PlannerTaskCreate,
    PlannerTaskData,
    PlannerTaskUpdate,
)
from gurukul_be.services.planner import (
    create_calendar_entry,
    create_task,
    delete_task,
    list_calendar_entries,
    list_tasks,
    update_task,
)

router = APIRouter(prefix="/planner", tags=["planner"])


@router.post(
    "/tasks",
    response_model=ApiResponse[PlannerTaskData],
    status_code=status.HTTP_201_CREATED,
)
async def post_task(
    request: PlannerTaskCreate,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    task = await create_task(session, student, request)
    return success_response(PlannerTaskData.model_validate(task), status.HTTP_201_CREATED)


@router.get("/tasks", response_model=ApiResponse[list[PlannerTaskData]])
async def get_tasks(
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
    task_status: Annotated[
        Literal["all", "active", "completed"],
        Query(alias="status"),
    ] = "all",
) -> dict[str, object]:
    tasks = await list_tasks(session, student.id, task_status)
    return success_response(
        [PlannerTaskData.model_validate(task) for task in tasks],
        status.HTTP_200_OK,
    )


@router.patch(
    "/tasks/{task_id}",
    response_model=ApiResponse[PlannerTaskData],
)
async def patch_task(
    task_id: UUID,
    request: PlannerTaskUpdate,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    task = await update_task(session, student.id, task_id, request)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    return success_response(PlannerTaskData.model_validate(task), status.HTTP_200_OK)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_task(
    task_id: UUID,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    deleted = await delete_task(session, student.id, task_id)
    if not deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/calendar-items",
    response_model=ApiResponse[PlannerCalendarEntryData],
    status_code=status.HTTP_201_CREATED,
)
async def post_calendar_entry(
    request: PlannerCalendarEntryCreate,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    entry = await create_calendar_entry(session, student, request)
    return success_response(
        PlannerCalendarEntryData.model_validate(entry),
        status.HTTP_201_CREATED,
    )


@router.get(
    "/calendar-items",
    response_model=ApiResponse[list[PlannerCalendarEntryData]],
)
async def get_calendar_entries(
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
) -> dict[str, object]:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide both start_date and end_date, or neither.",
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be on or before end_date.",
        )
    entries = await list_calendar_entries(
        session,
        student.id,
        start_date,
        end_date,
    )
    return success_response(
        [PlannerCalendarEntryData.model_validate(entry) for entry in entries],
        status.HTTP_200_OK,
    )
