import json
import uuid
from collections import defaultdict
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.integrations.ai_client import (
    AIServiceError,
    get_ai_http_client,
    run_ai_speech,
)
from gurukul_be.models.classroom import (
    ClassroomMCQ,
    ClassroomMCQAnswer,
    ClassroomMessage,
    ClassroomSession,
)
from gurukul_be.models.identity import User
from gurukul_be.schemas.classroom import (
    ClassroomCatalogData,
    ClassroomCatalogSubject,
    ClassroomMessageData,
    ClassroomSessionCreateRequest,
    ClassroomSessionData,
    CreateMessageRequest,
    SubmitMCQData,
    SubmitMCQRequest,
)
from gurukul_be.schemas.common import ApiResponse
from gurukul_be.services.classroom import (
    IdempotencyKeyReuseError,
    LessonEndGenerationError,
    LessonEndNotAvailableError,
    LessonQuizPendingError,
    create_student_message,
    get_or_create_session,
    submit_mcq,
)

router = APIRouter(prefix="/classroom", tags=["classroom"])


@router.get("/catalog", response_model=ApiResponse[ClassroomCatalogData])
async def get_catalog() -> dict[str, object]:
    return success_response(
        {
            "subject": "Mathematics",
            "teacher_name": "Math Teacher",
            "subjects": [
                ClassroomCatalogSubject(
                    subject="Mathematics",
                    teacher_name="Math Teacher",
                ),
                ClassroomCatalogSubject(
                    subject="Science",
                    teacher_name="Science Teacher",
                ),
                ClassroomCatalogSubject(
                    subject="English",
                    teacher_name="English Teacher",
                ),
            ],
        },
        status.HTTP_200_OK,
    )


@router.post("/sessions", response_model=ApiResponse[ClassroomSessionData])
async def open_session(
    request: ClassroomSessionCreateRequest,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    classroom = await get_or_create_session(
        db,
        user,
        request.grade_level,
        request.subject,
    )
    return success_response(
        {
            "id": classroom.id,
            "subject": classroom.subject,
            "grade_level": classroom.grade_level,
            "teacher_name": classroom.teacher_name,
            "lesson_topic": classroom.lesson_topic,
            "lesson_position": classroom.lesson_position,
            "interaction_state": classroom.interaction_state,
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
    history_messages = list(result.scalars().all())
    message_ids = [message.id for message in history_messages]
    mcqs_by_message_id: dict[uuid.UUID, list[dict[str, object]]] = defaultdict(list)
    if message_ids:
        mcqs = list(
            (
                await db.execute(
                    select(ClassroomMCQ)
                    .where(ClassroomMCQ.message_id.in_(message_ids))
                    .order_by(ClassroomMCQ.created_at.asc())
                )
            ).scalars().all()
        )
        mcq_ids = [mcq.id for mcq in mcqs]
        answers_by_mcq_id: dict[uuid.UUID, ClassroomMCQAnswer] = {}
        if mcq_ids:
            answers_by_mcq_id = {
                answer.mcq_id: answer
                for answer in (
                    await db.execute(
                        select(ClassroomMCQAnswer).where(
                            ClassroomMCQAnswer.student_id == user.id,
                            ClassroomMCQAnswer.mcq_id.in_(mcq_ids),
                        )
                    )
                ).scalars().all()
            }
        for mcq in mcqs:
            answer = answers_by_mcq_id.get(mcq.id)
            if mcq.message_id is None:
                continue
            mcqs_by_message_id[mcq.message_id].append(
                {
                    "id": mcq.id,
                    "question": mcq.question,
                    "options": json.loads(mcq.options),
                    "status": mcq.status,
                    "selected_option_id": (
                        answer.selected_option_id if answer is not None else None
                    ),
                    "is_correct": answer.is_correct if answer is not None else None,
                }
            )
    messages = [
        {
            "id": message.id,
            "role": message.role,
            "content": message.content,
            "mcqs": mcqs_by_message_id.get(message.id, []),
            "lesson_topic": classroom.lesson_topic,
            "lesson_position": classroom.lesson_position,
        }
        for message in history_messages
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
    except IdempotencyKeyReuseError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except LessonQuizPendingError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except LessonEndNotAvailableError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except LessonEndGenerationError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except AIServiceError:
        raise
    except RuntimeError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    return success_response(result, status.HTTP_200_OK)


@router.post(
    "/sessions/{session_id}/messages/{message_id}/audio",
    response_class=Response,
    responses={
        200: {
            "content": {
                "audio/mpeg": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
            "description": "Generated speech audio for the teacher message.",
        }
    },
)
async def get_teacher_message_audio(
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_student)],
    db: Annotated[AsyncSession, Depends(get_db)],
    ai_client: Annotated[httpx.AsyncClient, Depends(get_ai_http_client)],
) -> Response:
    classroom = await _get_owned_session(db, user, session_id)
    teacher_message = await db.scalar(
        select(ClassroomMessage).where(
            ClassroomMessage.id == message_id,
            ClassroomMessage.session_id == classroom.id,
            ClassroomMessage.role == "teacher",
            ClassroomMessage.status == "completed",
        )
    )
    if teacher_message is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="Completed teacher message not found",
        )
    audio = await run_ai_speech(teacher_message.content, ai_client)
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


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
        result = await submit_mcq(
            db,
            user,
            session_id,
            mcq_id,
            request.option_id,
            request.idempotency_key,
        )
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except PermissionError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error
    except IdempotencyKeyReuseError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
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
