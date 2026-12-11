import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.integrations.ai_client import create_chat_run
from gurukul_be.models.chat import Subject, TeacherBot
from gurukul_be.models.identity import User
from gurukul_be.models.practice import PracticeAttempt, PracticeQuestion
from gurukul_be.schemas.internal_ai import (
    AIChatMessage,
    AIChatRunRequest,
    AIStudentContext,
)
from gurukul_be.schemas.practice import (
    PracticeAnswerCreate,
    PracticeAttemptCreate,
    PracticeAttemptData,
    PracticeHintData,
    PracticeOptionData,
    PracticeQuestionData,
    PracticeQuestionResult,
    PracticeResultsData,
    PracticeRetakeData,
    PracticeSubmitRequest,
)

SECONDS_PER_QUESTION = 30
PRACTICE_SUBJECTS: dict[
    tuple[str, str],
    tuple[
        Literal["teacher_math", "teacher_science", "teacher_english"],
        Literal["subject_math", "subject_science", "subject_english"],
    ],
] = {
    ("mathematics", "teacher_math"): ("teacher_math", "subject_math"),
    ("science", "teacher_science"): ("teacher_science", "subject_science"),
    ("english", "teacher_english"): ("teacher_english", "subject_english"),
}


async def create_attempt(
    session: AsyncSession,
    student: User,
    request: PracticeAttemptCreate,
    *,
    retake_of: UUID | None = None,
) -> PracticeAttemptData:
    subject_and_teacher = (
        await session.execute(
            select(Subject, TeacherBot)
            .join(TeacherBot, TeacherBot.subject_id == Subject.id)
            .where(
                Subject.public_id == request.subject_id,
                Subject.status == "published",
                TeacherBot.status == "enabled",
            )
        )
    ).one_or_none()
    if subject_and_teacher is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="The selected subject is not available",
        )
    subject, teacher = subject_and_teacher
    ai_subject = PRACTICE_SUBJECTS.get((subject.slug, teacher.id))
    if ai_subject is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected subject is not supported for independent practice.",
        )
    if not teacher.min_grade <= request.grade_level <= teacher.max_grade:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected subject does not support this grade",
        )

    request_id = str(uuid4())
    grade_topic = (
        f"Grade {request.grade_level} {subject.name} curriculum topics, "
        "concepts, and worked examples"
    )
    ai_request = AIChatRunRequest(
        request_id=request_id,
        idempotency_key=request_id,
        operation="lesson_turn",
        user_ref=str(student.id),
        conversation_ref=str(uuid4()),
        teacher_bot_id=ai_subject[0],
        subject_id=ai_subject[1],
        student_context=AIStudentContext(
            grade_level=str(request.grade_level),
            language=(
                student.profile.preferred_language
                if student.profile and student.profile.preferred_language
                else "en"
            ),
        ),
        messages=[
            AIChatMessage(
                role="user",
                content=(
                    f"Generate exactly {request.question_count} independent "
                    f"{subject.name} practice questions for grade "
                    f"{request.grade_level}."
                ),
                created_at=datetime.now(UTC),
            )
        ],
        lesson_state={
            "topic": grade_topic,
            "practice_quiz_requested": True,
            "practice_question_count": request.question_count,
        },
    )
    ai_result = await create_chat_run(ai_request)
    if (
        ai_result.status != "completed"
        or ai_result.lesson_progress.phase != "completed"
        or len(ai_result.mcqs) != request.question_count
    ):
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail="The AI service did not return the requested practice quiz.",
        )

    citations_by_id = {
        str(citation["source_id"]): citation
        for citation in ai_result.citations
        if isinstance(citation.get("source_id"), str)
    }
    for mcq in ai_result.mcqs:
        if not mcq.hint.strip() or any(
            source_id not in citations_by_id for source_id in mcq.citation_ids
        ):
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                detail="The AI service returned an incomplete practice question.",
            )

    started_at = datetime.now(UTC)
    duration_seconds = request.question_count * SECONDS_PER_QUESTION
    attempt = PracticeAttempt(
        student_id=student.id,
        subject_id=subject.id,
        grade_level=request.grade_level,
        question_count=request.question_count,
        duration_seconds=duration_seconds,
        started_at=started_at,
        expires_at=started_at + timedelta(seconds=duration_seconds),
        retake_of_id=retake_of,
    )
    session.add(attempt)
    await session.flush()
    for position, mcq in enumerate(ai_result.mcqs, start=1):
        session.add(
            PracticeQuestion(
                attempt_id=attempt.id,
                position=position,
                question=mcq.question,
                options=json.dumps(
                    [option.model_dump(mode="json") for option in mcq.options]
                ),
                correct_option_id=mcq.correct_option_id,
                hint=mcq.hint,
                explanation=mcq.explanation,
                citations=json.dumps(
                    [citations_by_id[source_id] for source_id in mcq.citation_ids]
                ),
            )
        )
    await session.commit()
    return await get_attempt(session, student.id, attempt.id)


async def get_attempt(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
) -> PracticeAttemptData:
    attempt = await _owned_attempt(session, student_id, attempt_id)
    questions = list(
        (
            await session.scalars(
                select(PracticeQuestion)
                .where(PracticeQuestion.attempt_id == attempt.id)
                .order_by(PracticeQuestion.position)
            )
        ).all()
    )
    answered_count = sum(question.selected_option_id is not None for question in questions)
    public_subject_id = await session.scalar(
        select(Subject.public_id).where(Subject.id == attempt.subject_id)
    )
    subject_name = await session.scalar(
        select(Subject.name).where(Subject.id == attempt.subject_id)
    )
    if public_subject_id is None or subject_name is None:
        raise RuntimeError("A persisted practice attempt must have a subject")
    server_time = datetime.now(UTC)
    return PracticeAttemptData(
        id=attempt.id,
        subject_id=public_subject_id,
        subject_name=subject_name,
        grade_level=attempt.grade_level,
        status=attempt.status,
        question_count=attempt.question_count,
        duration_seconds=attempt.duration_seconds,
        started_at=attempt.started_at,
        expires_at=attempt.expires_at,
        server_time=server_time,
        is_expired=(
            attempt.status == "in_progress" and attempt.expires_at <= server_time
        ),
        answered_count=answered_count,
        score=attempt.score,
        questions=[
            PracticeQuestionData(
                id=question.id,
                position=question.position,
                question=question.question,
                options=_decode_options(question.options),
                selected_option_id=question.selected_option_id,
                is_answered=question.selected_option_id is not None,
            )
            for question in questions
        ],
    )


async def submit_answer(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
    request: PracticeAnswerCreate,
) -> dict[str, object]:
    attempt = await _owned_attempt(session, student_id, attempt_id, for_update=True)
    if attempt.status != "in_progress":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This practice attempt is already complete",
        )
    if attempt.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Time is up. Submit the quiz to see your result.",
        )
    question = await session.scalar(
        select(PracticeQuestion)
        .where(
            PracticeQuestion.id == request.question_id,
            PracticeQuestion.attempt_id == attempt.id,
        )
        .with_for_update()
    )
    if question is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Question not found")
    if question.selected_option_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="An answer has already been submitted for this question",
        )
    options = _decode_options(question.options)
    if request.option_id not in {option.id for option in options}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="option_id must match one of the question's options",
        )
    question.selected_option_id = request.option_id
    question.is_correct = request.option_id == question.correct_option_id
    question.answered_at = datetime.now(UTC)
    answered_count = await session.scalar(
        select(func.count(PracticeQuestion.id)).where(
            PracticeQuestion.attempt_id == attempt.id,
            PracticeQuestion.selected_option_id.is_not(None),
        )
    )
    completed = answered_count == attempt.question_count
    score: int | None = None
    if completed:
        attempt.status = "completed"
        attempt.completed_at = datetime.now(UTC)
        score = await session.scalar(
            select(func.count(PracticeQuestion.id)).where(
                PracticeQuestion.attempt_id == attempt.id,
                PracticeQuestion.is_correct.is_(True),
            )
        )
        attempt.score = int(score or 0)
    await session.commit()
    return {
        "attempt_id": attempt.id,
        "question_id": question.id,
        "is_answered": True,
        "attempt_completed": completed,
        "answered_count": answered_count,
        "question_count": attempt.question_count,
        "score": attempt.score if completed else None,
    }


async def submit_attempt(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
    request: PracticeSubmitRequest,
) -> PracticeResultsData:
    attempt = await _owned_attempt(session, student_id, attempt_id, for_update=True)
    if attempt.status == "completed":
        return await get_results(session, student_id, attempt_id)

    now = datetime.now(UTC)
    expired = attempt.expires_at <= now
    if request.timed_out and not expired:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The quiz timer has not expired yet.",
        )
    if expired and not request.timed_out:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Time is up. Submit the quiz as timed out to see your result.",
        )

    questions = list(
        (
            await session.scalars(
                select(PracticeQuestion)
                .where(PracticeQuestion.attempt_id == attempt.id)
                .order_by(PracticeQuestion.position)
                .with_for_update()
            )
        ).all()
    )
    if len(questions) != attempt.question_count:
        raise RuntimeError("A quiz attempt must contain its configured questions")

    answers_by_question = {
        answer.question_id: answer.option_id for answer in request.answers
    }
    questions_by_id = {question.id: question for question in questions}
    unknown_question_ids = set(answers_by_question) - set(questions_by_id)
    if unknown_question_ids:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="One or more submitted questions do not belong to this quiz.",
        )

    for question in questions:
        selected_option_id = answers_by_question.get(question.id)
        if selected_option_id is not None:
            options = _decode_options(question.options)
            if selected_option_id not in {option.id for option in options}:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A submitted option does not belong to its question.",
                )
        question.selected_option_id = selected_option_id
        question.is_correct = (
            selected_option_id == question.correct_option_id
            if selected_option_id is not None
            else None
        )
        question.answered_at = now if selected_option_id is not None else None

    attempt.status = "completed"
    attempt.completed_at = now
    attempt.completed_by_timeout = request.timed_out
    attempt.score = sum(question.is_correct is True for question in questions)
    await session.commit()
    return await get_results(session, student_id, attempt.id)


async def get_results(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
) -> PracticeResultsData:
    attempt = await _owned_attempt(session, student_id, attempt_id)
    if attempt.status != "completed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Submit the quiz before requesting results.",
        )
    questions = list(
        (
            await session.scalars(
                select(PracticeQuestion)
                .where(PracticeQuestion.attempt_id == attempt.id)
                .order_by(PracticeQuestion.position)
            )
        ).all()
    )
    if len(questions) != attempt.question_count:
        raise RuntimeError("A completed quiz attempt must have all its questions")
    public_subject_id = await session.scalar(
        select(Subject.public_id).where(Subject.id == attempt.subject_id)
    )
    subject_name = await session.scalar(
        select(Subject.name).where(Subject.id == attempt.subject_id)
    )
    if public_subject_id is None or subject_name is None:
        raise RuntimeError("A persisted practice attempt must have a subject")
    return PracticeResultsData(
        attempt_id=attempt.id,
        subject_id=public_subject_id,
        subject_name=subject_name,
        grade_level=attempt.grade_level,
        status=attempt.status,
        score=attempt.score,
        total_questions=attempt.question_count,
        completed_by_timeout=attempt.completed_by_timeout,
        answered_count=sum(
            question.selected_option_id is not None for question in questions
        ),
        results=[_question_result(question) for question in questions],
    )


async def get_hint(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
    question_id: UUID,
) -> PracticeHintData:
    attempt = await _owned_attempt(session, student_id, attempt_id)
    question = await session.scalar(
        select(PracticeQuestion).where(
            PracticeQuestion.id == question_id,
            PracticeQuestion.attempt_id == attempt.id,
        )
    )
    if question is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Question not found")
    if attempt.status == "in_progress" and attempt.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The quiz timer has expired.",
        )
    return PracticeHintData(
        attempt_id=attempt.id,
        question_id=question.id,
        hint=question.hint,
    )


async def retake_attempt(
    session: AsyncSession,
    student: User,
    attempt_id: UUID,
    question_count: int | None,
) -> PracticeRetakeData:
    previous = await _owned_attempt(session, student.id, attempt_id)
    if previous.status != "completed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Only a completed attempt can be retaken",
        )
    subject = await session.get(Subject, previous.subject_id)
    if subject is None:
        raise RuntimeError("A persisted practice attempt must have a subject")
    request = PracticeAttemptCreate(
        subject_id=subject.public_id,
        grade_level=previous.grade_level,
        question_count=(
            question_count
            if question_count is not None
            else _question_count_from_database(previous.question_count)
        ),
    )
    next_attempt = await create_attempt(
        session,
        student,
        request,
        retake_of=previous.id,
    )
    return PracticeRetakeData(
        previous_attempt_id=previous.id,
        attempt=next_attempt,
    )


async def _owned_attempt(
    session: AsyncSession,
    student_id: UUID,
    attempt_id: UUID,
    *,
    for_update: bool = False,
) -> PracticeAttempt:
    statement = select(PracticeAttempt).where(
        PracticeAttempt.id == attempt_id,
        PracticeAttempt.student_id == student_id,
    )
    if for_update:
        statement = statement.with_for_update()
    attempt = await session.scalar(statement)
    if attempt is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="Practice attempt not found",
        )
    return attempt


def _decode_options(value: str) -> list[PracticeOptionData]:
    return [PracticeOptionData.model_validate(option) for option in json.loads(value)]


def _question_count_from_database(value: int) -> int:
    if not 1 <= value <= 10:
        raise RuntimeError("A persisted quiz attempt must have one to ten questions")
    return value


def _question_result(question: PracticeQuestion) -> PracticeQuestionResult:
    return PracticeQuestionResult(
        id=question.id,
        position=question.position,
        question=question.question,
        options=_decode_options(question.options),
        selected_option_id=question.selected_option_id,
        correct_option_id=question.correct_option_id,
        is_correct=question.is_correct,
        explanation=question.explanation,
        citations=json.loads(question.citations),
    )
