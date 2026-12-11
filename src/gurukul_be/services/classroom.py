import json
import logging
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

END_LESSON_MIN_POSITION = 5
CLASSROOM_SUBJECTS: dict[
    str,
    tuple[
        Literal["teacher_math", "teacher_science", "teacher_english"],
        Literal["subject_math", "subject_science", "subject_english"],
        str,
    ],
] = {
    "Mathematics": ("teacher_math", "subject_math", "Math Teacher"),
    "Science": ("teacher_science", "subject_science", "Science Teacher"),
    "English": ("teacher_english", "subject_english", "English Teacher"),
}
logger = logging.getLogger(__name__)


class IdempotencyKeyReuseError(Exception):
    pass


class LessonQuizPendingError(Exception):
    pass


class LessonEndNotAvailableError(Exception):
    pass


class LessonEndGenerationError(Exception):
    pass


async def get_or_create_session(
    session: AsyncSession,
    user: User,
    grade_level: str,
    subject: str = "Mathematics",
) -> ClassroomSession:
    if subject not in CLASSROOM_SUBJECTS:
        raise ValueError(f"Unsupported classroom subject: {subject}")
    _teacher_id, _subject_id, teacher_name = CLASSROOM_SUBJECTS[subject]
    statement = (
        select(ClassroomSession)
        .where(
            ClassroomSession.student_id == user.id,
            ClassroomSession.subject == subject,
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
        subject=subject,
        grade_level=grade_level,
        teacher_name=teacher_name,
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
    classroom.interaction_state = greeting.interaction_state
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
        if existing.role != "student" or existing.content != content:
            raise IdempotencyKeyReuseError(
                "This idempotency key was already used for a different message. "
                "Send a new idempotency key for each new message."
            )
        teacher_message = (
            await session.execute(
                select(ClassroomMessage).where(
                    ClassroomMessage.reply_to_message_id == existing.id,
                    ClassroomMessage.role == "teacher",
                )
            )
        ).scalar_one_or_none()
        if teacher_message is None:
            raise IdempotencyKeyReuseError(
                "The matching message has no completed response yet. Retry it later."
            )
        mcqs = list(
            (
                await session.execute(
                    select(ClassroomMCQ).where(
                        ClassroomMCQ.message_id == teacher_message.id
                    )
                )
            ).scalars().all()
        )
        mcq_ids = [mcq.id for mcq in mcqs]
        answers_by_mcq_id = (
            {
                answer.mcq_id: answer
                for answer in (
                    await session.execute(
                        select(ClassroomMCQAnswer).where(
                            ClassroomMCQAnswer.student_id == user.id,
                            ClassroomMCQAnswer.mcq_id.in_(mcq_ids),
                        )
                    )
                ).scalars().all()
            }
            if mcq_ids
            else {}
        )
        return _message_result(
            teacher_message,
            classroom,
            mcqs,
            answers_by_mcq_id,
        )

    pending_quiz = (
        await session.execute(
            select(ClassroomMCQ.id).where(
                ClassroomMCQ.session_id == classroom.id,
                ClassroomMCQ.status == "pending",
            ).limit(1)
        )
    ).scalar_one_or_none()
    if pending_quiz is not None:
        raise LessonQuizPendingError(
            "Answer the current lesson quiz before sending another lesson message."
        )

    end_lesson_requested = _is_end_lesson_command(content)
    if end_lesson_requested and classroom.lesson_position < END_LESSON_MIN_POSITION:
        raise LessonEndNotAvailableError(
            "You can end the lesson once lesson position reaches "
            f"{END_LESSON_MIN_POSITION}. "
            f"Current position: {classroom.lesson_position}."
        )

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
    ai_request = _build_ai_request(
        user,
        classroom,
        operation="lesson_turn",
        idempotency_key=f"classroom:{classroom.id}:{idempotency_key}",
        messages=history,
        end_lesson_requested=end_lesson_requested,
    )
    result = await create_chat_run(ai_request)
    if end_lesson_requested and (
        result.lesson_progress.phase != "completed"
        or not 4 <= len(result.mcqs) <= 5
    ):
        logger.warning(
            "AI did not complete a requested classroom lesson "
            "(request_id=%s, session_id=%s, lesson_position=%s, "
            "phase=%s, next_action=%s, mcq_count=%s)",
            ai_request.request_id,
            classroom.id,
            classroom.lesson_position,
            result.lesson_progress.phase,
            result.lesson_progress.next_action,
            len(result.mcqs),
        )
        await session.rollback()
        raise LessonEndGenerationError(
            "The AI couldn't generate the lesson quiz. Please try again with a "
            "new idempotency key."
        )

    teacher_message = ClassroomMessage(
        session_id=classroom.id,
        role="teacher",
        content=result.content.text,
        citations=json.dumps(result.citations),
        reply_to_message_id=student_message.id,
        status="completed",
    )
    session.add(teacher_message)
    await session.flush()

    mcqs = [
        ClassroomMCQ(
            session_id=classroom.id,
            message_id=teacher_message.id,
            question=mcq.question,
            options=json.dumps(
                [option.model_dump(mode="json") for option in mcq.options]
            ),
            correct_option_id=mcq.correct_option_id,
            explanation=mcq.explanation,
            status="pending",
        )
        for mcq in result.mcqs
    ]
    session.add_all(mcqs)
    if mcqs:
        await session.flush()

    _apply_lesson_progress(classroom, result)
    await session.commit()
    await session.refresh(teacher_message)
    return _message_result(teacher_message, classroom, mcqs)


async def submit_mcq(
    session: AsyncSession,
    user: User,
    session_id: uuid.UUID,
    mcq_id: uuid.UUID,
    option_id: str,
    idempotency_key: str,
) -> dict[str, Any]:
    classroom = (
        await session.execute(
            select(ClassroomSession)
            .where(
                ClassroomSession.id == session_id,
                ClassroomSession.student_id == user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if classroom is None:
        raise PermissionError("Classroom session does not belong to this student")

    mcq = (
        await session.execute(
            select(ClassroomMCQ).where(
                ClassroomMCQ.id == mcq_id,
                ClassroomMCQ.session_id == classroom.id,
            )
        )
    ).scalar_one_or_none()
    if mcq is None:
        raise LookupError("MCQ not found")

    options = json.loads(mcq.options)
    if not any(option["id"] == option_id for option in options):
        raise ValueError("Selected option is not part of this MCQ")

    key_usage = (
        await session.execute(
            select(ClassroomMCQAnswer).where(
                ClassroomMCQAnswer.student_id == user.id,
                ClassroomMCQAnswer.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if key_usage is not None and (
        key_usage.mcq_id != mcq.id or key_usage.selected_option_id != option_id
    ):
        raise IdempotencyKeyReuseError(
            "This idempotency key was already used for a different MCQ answer."
        )

    existing = (
        await session.execute(
            select(ClassroomMCQAnswer).where(
                ClassroomMCQAnswer.mcq_id == mcq_id,
                ClassroomMCQAnswer.student_id == user.id,
            )
        )
    ).scalar_one_or_none()
    is_new_answer = existing is None
    if existing is not None:
        if existing.selected_option_id != option_id:
            raise IdempotencyKeyReuseError(
                "An answer for this MCQ was already submitted and cannot be changed."
            )
        is_correct = existing.is_correct
    else:
        if mcq.status != "pending":
            raise LookupError("MCQ is no longer accepting answers")
        is_correct = option_id == mcq.correct_option_id
        session.add(
            ClassroomMCQAnswer(
                mcq_id=mcq_id,
                student_id=user.id,
                selected_option_id=option_id,
                idempotency_key=idempotency_key,
                is_correct=is_correct,
            )
        )
        mcq.status = "answered"
        await session.flush()

    if mcq.message_id is None:
        quiz_mcqs = [mcq]
    else:
        quiz_mcqs = list(
            (
                await session.execute(
                    select(ClassroomMCQ).where(
                        ClassroomMCQ.message_id == mcq.message_id
                    )
                )
            ).scalars().all()
        )
    quiz_completed = bool(quiz_mcqs) and all(
        quiz_mcq.status == "answered" for quiz_mcq in quiz_mcqs
    )
    answer_rows = list(
        (
            await session.execute(
                select(ClassroomMCQAnswer).where(
                    ClassroomMCQAnswer.student_id == user.id,
                    ClassroomMCQAnswer.mcq_id.in_(
                        [quiz_mcq.id for quiz_mcq in quiz_mcqs]
                    ),
                )
            )
        ).scalars().all()
    )
    if quiz_completed and is_new_answer:
        classroom.lesson_position += 1
    if is_new_answer:
        await session.commit()

    return {
        "mcq_id": mcq_id,
        "is_correct": is_correct,
        "selected_option_id": option_id,
        "explanation": mcq.explanation,
        "quiz_completed": quiz_completed,
        "correct_answers": sum(answer.is_correct for answer in answer_rows),
        "total_questions": len(quiz_mcqs),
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
    end_lesson_requested: bool = False,
) -> AIChatRunRequest:
    lesson_start = operation == "lesson_start"
    return AIChatRunRequest(
        request_id=f"req_{uuid.uuid4().hex}",
        idempotency_key=idempotency_key,
        operation=operation,
        user_ref=str(user.id),
        conversation_ref=str(classroom.id),
        teacher_bot_id=CLASSROOM_SUBJECTS[classroom.subject][0],
        subject_id=CLASSROOM_SUBJECTS[classroom.subject][1],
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
                "interaction_state": (
                    getattr(classroom, "interaction_state", None) or "lesson"
                ),
                "end_lesson_requested": end_lesson_requested,
            }
        ),
        limits=AIChatLimits(),
    )


def _is_end_lesson_command(content: str) -> bool:
    normalized = " ".join(
        "".join(character if character.isalnum() else " " for character in content.casefold())
        .split()
    )
    return normalized in {"end lesson", "end the lesson"}


def _apply_lesson_progress(
    classroom: ClassroomSession,
    result: AIChatRunResponse,
) -> None:
    classroom.interaction_state = result.interaction_state
    if (
        result.model.logical_route == "off_topic_fallback"
        or result.interaction_state == "awaiting_resume"
    ):
        return
    classroom.lesson_topic = result.lesson_progress.topic
    if result.lesson_progress.phase != "completed":
        classroom.lesson_position += 1


def _message_result(
    message: ClassroomMessage,
    classroom: ClassroomSession,
    mcqs: list[ClassroomMCQ] | None = None,
    answers_by_mcq_id: dict[uuid.UUID, ClassroomMCQAnswer] | None = None,
) -> dict[str, Any]:
    citations = json.loads(message.citations) if message.citations else []
    answers = answers_by_mcq_id or {}
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "citations": citations,
        "mcqs": [
            {
                "id": mcq.id,
                "question": mcq.question,
                "options": json.loads(mcq.options),
                "status": mcq.status,
                "selected_option_id": (
                    answers[mcq.id].selected_option_id
                    if mcq.id in answers
                    else None
                ),
                "is_correct": (
                    answers[mcq.id].is_correct if mcq.id in answers else None
                ),
            }
            for mcq in mcqs or []
        ],
        "lesson_topic": classroom.lesson_topic,
        "lesson_position": classroom.lesson_position,
    }
