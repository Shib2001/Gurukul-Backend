from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.models.identity import User
from gurukul_be.schemas.common import ApiResponse
from gurukul_be.schemas.dashboard import (
    CurrentLessonData,
    MarksAnalyticsData,
    ReportCardData,
)
from gurukul_be.services.dashboard import (
    get_marks_analytics,
    get_report_card,
    list_current_lessons,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get(
    "/current-lessons",
    response_model=ApiResponse[list[CurrentLessonData]],
)
async def get_current_lessons(
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    lessons = await list_current_lessons(session, student.id)
    return success_response(lessons, status.HTTP_200_OK)


@router.get(
    "/marks",
    response_model=ApiResponse[MarksAnalyticsData],
)
async def get_dashboard_marks(
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
    period: Annotated[Literal["weekly", "monthly"], Query()] = "weekly",
) -> dict[str, object]:
    marks = await get_marks_analytics(session, student.id, period)
    return success_response(marks, status.HTTP_200_OK)


@router.get(
    "/report-card",
    response_model=ApiResponse[ReportCardData],
)
async def get_dashboard_report_card(
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
    period: Annotated[Literal["weekly", "monthly"], Query()] = "weekly",
) -> dict[str, object]:
    report_card = await get_report_card(session, student, period)
    return success_response(report_card, status.HTTP_200_OK)
