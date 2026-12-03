import json
import uuid
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.integrations.ai_client import create_chat_run
from gurukul_be.models.classroom import (
    ClassroomMCQ,
    ClassroomMCQAnswer,
    ClassroomMessage,
    ClassroomSession,
)
from gurukul_be.models.identity import User
from gurukul_be.schemas.internal_ai import (
    AIChatLimits,
    AIChatMessage,
    AIChatRunRequest,
    AIChatRunResponse,
    AIStudentContext,
)


async def get_or_create_session(
    session: AsyncSession,
    user: User,
    grade_level: str,
) -> ClassroomSession:
    statement = (
        select(ClassroomSession)
        .where(
            ClassroomSession.student_id == user.id,
            ClassroomSession.subject == "Mathematics",
            ClassroomSession.grade_level == grade_level,
            ClassroomSession.status == "active",
        )
        .order_by(ClassroomSession.updated_at.desc())
        .limit(1)
    )
    result = await session.execute(statement)
    classroom = result.scalar_one_or_none()
    if classroom is not None:
        return classroom

    classroom = ClassroomSession(
        student_id=user.id,
        subject="Mathematics",
        grade_level=grade_level,
        teacher_name="Math Teacher",
        lesson_topic="Introduction",
        lesson_position=0,
    )
    session.add(classroom)
    await session.flush()
    await session.refresh(classroom)

    greeting = await create_chat_run(
        _build_ai_request(
            user,
            classroom,
            operation="lesson_start",
            idempotency_key=f"greeting-{classroom.id}",
            messages=[],
        )
    )
    session.add(
        ClassroomMessage(
            session_id=classroom.id,
            role="teacher",
            content=greeting.content.text,
            citations=json.dumps(greeting.citations),
            status="completed",
        )
    )
    classroom.lesson_topic = greeting.lesson_progress.topic
    classroom.lesson_position = 1
    await session.commit()
    await session.refresh(classroom)
    return classroom


async def create_student_message(
    session: AsyncSession,
    user: User,
    classroom: ClassroomSession,
    content: str,
    idempotency_key: str,
) -> dict[str, Any]:
    existing = (
        await session.execute(
            select(ClassroomMessage).where(
                ClassroomMessage.session_id == classroom.id,
                ClassroomMessage.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _message_result(existing, classroom)

    student_message = ClassroomMessage(
        session_id=classroom.id,
        role="student",
        content=content,
        idempotency_key=idempotency_key,
        status="completed",
    )
    session.add(student_message)
    await session.flush()

    history = await _load_history(session, classroom.id)
    result = await create_chat_run(
        _build_ai_request(
            user,
            classroom,
            operation="lesson_turn",
            idempotency_key=f"classroom:{classroom.id}:{idempotency_key}",
            messages=history,
        )
    )

    teacher_message = ClassroomMessage(
        session_id=classroom.id,
        role="teacher",
        content=result.content.text,
        citations=json.dumps(result.citations),
        status="completed",
    )
    session.add(teacher_message)
    await session.flush()

    mcq: ClassroomMCQ | None = None
    _apply_lesson_progress(classroom, result)
    await session.commit()
    await session.refresh(teacher_message)
    if mcq is not None:
        await session.refresh(mcq)
    return _message_result(teacher_message, classroom, mcq)


async def submit_mcq(
    session: AsyncSession,
    user: User,
    mcq_id: uuid.UUID,
    option_id: str,
) -> dict[str, Any]:
    mcq = (
        await session.execute(select(ClassroomMCQ).where(ClassroomMCQ.id == mcq_id))
    ).scalar_one_or_none()
    if mcq is None:
        raise LookupError("MCQ not found")

    classroom = (
        await session.execute(
            select(ClassroomSession).where(
                ClassroomSession.id == mcq.session_id,
                ClassroomSession.student_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if classroom is None:
        raise PermissionError("MCQ does not belong to this student")

    existing = (
        await session.execute(
            select(ClassroomMCQAnswer).where(
                ClassroomMCQAnswer.mcq_id == mcq_id,
                ClassroomMCQAnswer.student_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        is_correct = existing.is_correct
    else:
        is_correct = option_id == mcq.correct_option_id
        session.add(
            ClassroomMCQAnswer(
                mcq_id=mcq_id,
                student_id=user.id,
                selected_option_id=option_id,
                is_correct=is_correct,
            )
        )
        mcq.status = "answered"
        classroom.lesson_position += 1
        await session.commit()

    return {
        "mcq_id": mcq_id,
        "is_correct": is_correct,
        "explanation": mcq.explanation,
        "next_lesson_topic": classroom.lesson_topic,
        "next_lesson_position": classroom.lesson_position,
    }


async def _load_history(
    session: AsyncSession, session_id: uuid.UUID
) -> list[AIChatMessage]:
    result = await session.execute(
        select(ClassroomMessage)
        .where(ClassroomMessage.session_id == session_id)
        .order_by(ClassroomMessage.created_at.desc())
        .limit(12)
    )
    messages = list(reversed(result.scalars().all()))
    return [
        AIChatMessage(
            role="assistant" if message.role == "teacher" else "user",
            content=message.content,
            created_at=message.created_at,
        )
        for message in messages[-12:]
    ]


def _build_ai_request(
    user: User,
    classroom: ClassroomSession,
    *,
    operation: Literal["lesson_start", "lesson_turn"],
    idempotency_key: str,
    messages: list[AIChatMessage],
) -> AIChatRunRequest:
    lesson_start = operation == "lesson_start"
    return AIChatRunRequest(
        request_id=f"req_{uuid.uuid4().hex}",
        idempotency_key=idempotency_key,
        operation=operation,
        user_ref=str(user.id),
        conversation_ref=str(classroom.id),
        teacher_bot_id="teacher_math",
        subject_id="subject_math",
        student_context=AIStudentContext(
            grade_level=classroom.grade_level,
            language=(user.profile.preferred_language if user.profile else "en"),
        ),
        messages=messages,
        lesson_state=(
            None
            if lesson_start
            else {
                "topic": classroom.lesson_topic,
                "phase": "checking_understanding",
                "understanding": "not_assessed",
                "next_action": "ask_question",
            }
        ),
        limits=AIChatLimits(),
    )


def _apply_lesson_progress(
    classroom: ClassroomSession,
    result: AIChatRunResponse,
) -> None:
    if result.model.logical_route == "off_topic_fallback":
        return
    classroom.lesson_topic = result.lesson_progress.topic
    classroom.lesson_position += 1


def _message_result(
    message: ClassroomMessage,
    classroom: ClassroomSession,
    mcq: ClassroomMCQ | None = None,
) -> dict[str, Any]:
    citations = json.loads(message.citations) if message.citations else []
    mcq_data = None
    if mcq is not None:
        mcq_data = {
            "id": mcq.id,
            "question": mcq.question,
            "options": json.loads(mcq.options),
        }
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "citations": citations,
        "mcq": mcq_data,
        "lesson_topic": classroom.lesson_topic,
        "lesson_position": classroom.lesson_position,
    }
