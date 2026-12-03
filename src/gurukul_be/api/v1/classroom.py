import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.integrations.ai_client import AIServiceError
from gurukul_be.models.classroom import ClassroomMessage, ClassroomSession
from gurukul_be.models.identity import User
from gurukul_be.schemas.classroom import (
    ClassroomCatalogData,
    ClassroomMessageData,
    ClassroomSessionCreateRequest,
    ClassroomSessionData,
    CreateMessageRequest,
    SubmitMCQData,
    SubmitMCQRequest,
)
from gurukul_be.schemas.common import ApiResponse
from gurukul_be.services.classroom import (
    create_student_message,
    get_or_create_session,
    submit_mcq,
)

router = APIRouter(prefix="/classroom", tags=["classroom"])


@router.get("/catalog", response_model=ApiResponse[ClassroomCatalogData])
async def get_catalog() -> dict[str, object]:
    return success_response(
        {"subject": "Mathematics", "teacher_name": "Math Teacher"},
        status.HTTP_200_OK,
    )


@router.post("/sessions", response_model=ApiResponse[ClassroomSessionData])
async def open_session(
    request: ClassroomSessionCreateRequest,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    classroom = await get_or_create_session(db, user, request.grade_level)
    return success_response(
        {
            "id": classroom.id,
            "subject": classroom.subject,
            "grade_level": classroom.grade_level,
            "teacher_name": classroom.teacher_name,
            "lesson_topic": classroom.lesson_topic,
            "lesson_position": classroom.lesson_position,
            "status": classroom.status,
        },
        status.HTTP_200_OK,
    )


@router.get(
    "/sessions/{session_id}/history",
    response_model=ApiResponse[list[ClassroomMessageData]],
)
async def get_history(
    session_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    classroom = await _get_owned_session(db, user, session_id)
    result = await db.execute(
        select(ClassroomMessage)
        .where(ClassroomMessage.session_id == classroom.id)
        .order_by(ClassroomMessage.created_at.asc())
        .limit(200)
    )
    messages = [
        {
            "id": message.id,
            "role": message.role,
            "content": message.content,
            "lesson_topic": classroom.lesson_topic,
            "lesson_position": classroom.lesson_position,
        }
        for message in result.scalars().all()
    ]
    return success_response(messages, status.HTTP_200_OK)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ApiResponse[ClassroomMessageData],
)
async def send_message(
    session_id: uuid.UUID,
    request: CreateMessageRequest,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    classroom = await _get_owned_session(db, user, session_id)
    try:
        result = await create_student_message(
            db,
            user,
            classroom,
            request.message,
            request.idempotency_key,
        )
    except AIServiceError:
        raise
    except RuntimeError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    return success_response(result, status.HTTP_200_OK)


@router.post(
    "/sessions/{session_id}/mcq/{mcq_id}/answers",
    response_model=ApiResponse[SubmitMCQData],
)
async def answer_mcq(
    session_id: uuid.UUID,
    mcq_id: uuid.UUID,
    request: SubmitMCQRequest,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    await _get_owned_session(db, user, session_id)
    try:
        result = await submit_mcq(db, user, mcq_id, request.option_id)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except PermissionError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error
    return success_response(result, status.HTTP_200_OK)


async def _get_owned_session(
    db: AsyncSession,
    user: User,
    session_id: uuid.UUID,
) -> ClassroomSession:
    classroom = (
        await db.execute(
            select(ClassroomSession).where(
                ClassroomSession.id == session_id,
                ClassroomSession.student_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if classroom is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Classroom session not found")
    return classroom
