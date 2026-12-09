from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.models.identity import User
from gurukul_be.schemas.common import ApiResponse
from gurukul_be.schemas.practice import (
    PracticeAnswerCreate,
    PracticeAnswerData,
    PracticeAttemptCreate,
    PracticeAttemptData,
    PracticeAttemptRetake,
    PracticeHintData,
    PracticeResultsData,
    PracticeRetakeData,
    PracticeSubmitRequest,
)
from gurukul_be.services.practice import (
    create_attempt,
    get_attempt,
    get_hint,
    get_results,
    retake_attempt,
    submit_answer,
    submit_attempt,
)

router = APIRouter(prefix="/quiz/attempts", tags=["quiz"])


@router.post(
    "",
    response_model=ApiResponse[PracticeAttemptData],
    status_code=status.HTTP_201_CREATED,
)
async def post_attempt(
    request: PracticeAttemptCreate,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    attempt = await create_attempt(session, student, request)
    return success_response(attempt, status.HTTP_201_CREATED)


@router.get("/{attempt_id}", response_model=ApiResponse[PracticeAttemptData])
async def get_practice_attempt(
    attempt_id: UUID,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    attempt = await get_attempt(session, student.id, attempt_id)
    return success_response(attempt, status.HTTP_200_OK)


@router.post(
    "/{attempt_id}/submit",
    response_model=ApiResponse[PracticeResultsData],
)
async def post_submit_attempt(
    attempt_id: UUID,
    request: PracticeSubmitRequest,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    result = await submit_attempt(session, student.id, attempt_id, request)
    return success_response(result, status.HTTP_200_OK)


@router.post(
    "/{attempt_id}/answers",
    response_model=ApiResponse[PracticeAnswerData],
    deprecated=True,
)
async def post_answer(
    attempt_id: UUID,
    request: PracticeAnswerCreate,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    answer = await submit_answer(session, student.id, attempt_id, request)
    return success_response(answer, status.HTTP_200_OK)


@router.get(
    "/{attempt_id}/results",
    response_model=ApiResponse[PracticeResultsData],
)
async def get_practice_results(
    attempt_id: UUID,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    results = await get_results(session, student.id, attempt_id)
    return success_response(results, status.HTTP_200_OK)


@router.post(
    "/{attempt_id}/questions/{question_id}/hint",
    response_model=ApiResponse[PracticeHintData],
)
async def post_hint(
    attempt_id: UUID,
    question_id: UUID,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, object]:
    hint = await get_hint(session, student.id, attempt_id, question_id)
    return success_response(hint, status.HTTP_200_OK)


@router.post(
    "/{attempt_id}/retake",
    response_model=ApiResponse[PracticeRetakeData],
    status_code=status.HTTP_201_CREATED,
)
async def post_retake(
    attempt_id: UUID,
    student: Annotated[User, Depends(get_current_student)],
    session: Annotated[AsyncSession, Depends(get_db)],
    request: PracticeAttemptRetake | None = None,
) -> dict[str, object]:
    retake = await retake_attempt(
        session,
        student,
        attempt_id,
        request.question_count if request else None,
    )
    return success_response(retake, status.HTTP_201_CREATED)
