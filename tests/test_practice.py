import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.main import app
from gurukul_be.models.practice import PracticeAttempt, PracticeQuestion
from gurukul_be.schemas.practice import (
    PracticeAnswerCreate,
    PracticeAttemptCreate,
    PracticeAttemptRetake,
    PracticeOptionData,
    PracticeSubmitRequest,
    PracticeSubmittedAnswer,
)
from gurukul_be.services.conversations import list_subjects
from gurukul_be.services.practice import (
    create_attempt,
    get_attempt,
    get_results,
    submit_answer,
    submit_attempt,
)

client = TestClient(app)


def test_practice_routes_are_registered() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/subjects" in paths
    assert "/api/v1/quiz/attempts" in paths
    assert "/api/v1/quiz/attempts/{attempt_id}/results" in paths
    assert "/api/v1/quiz/attempts/{attempt_id}/submit" in paths
    assert (
        paths["/api/v1/quiz/attempts/{attempt_id}/submit"]["post"]["responses"][
            "200"
        ]["description"]
        == "Successful Response"
    )
    assert paths["/api/v1/quiz/attempts"]["post"]["tags"] == ["quiz"]
    schemas = response.json()["components"]["schemas"]
    assert schemas["SubjectResponse"]["properties"]["id"]["format"] == "uuid"
    assert (
        schemas["PracticeAttemptCreate"]["properties"]["subject_id"]["format"]
        == "uuid"
    )
    assert (
        schemas["PracticeAttemptData"]["properties"]["expires_at"]["format"]
        == "date-time"
    )


@pytest.mark.parametrize("count", [1, 5, 10])
def test_quiz_question_count_accepts_one_through_ten(count: int) -> None:
    request = PracticeAttemptCreate(
        subject_id=uuid4(),
        grade_level=4,
        question_count=count,
    )
    retake = PracticeAttemptRetake(question_count=count)

    assert request.question_count == count
    assert retake.question_count == count


@pytest.mark.parametrize("count", [0, 11])
def test_quiz_question_count_has_friendly_validation_error(count: int) -> None:
    with pytest.raises(ValidationError) as error:
        PracticeAttemptCreate(
            subject_id=uuid4(),
            grade_level=4,
            question_count=count,
        )

    assert error.value.errors()[0]["msg"] == (
        "Choose a question count from 1 to 10."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("question_count", [1, 5, 10])
@pytest.mark.parametrize(
    ("subject_id", "subject_slug", "teacher_id", "subject_name"),
    [
        ("subject_math", "mathematics", "teacher_math", "Mathematics"),
        ("subject_science", "science", "teacher_science", "Science"),
        ("subject_english", "english", "teacher_english", "English"),
    ],
)
async def test_attempt_timer_is_30_seconds_per_question(
    question_count: int,
    subject_id: str,
    subject_slug: str,
    teacher_id: str,
    subject_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = SimpleNamespace(
        id=subject_id,
        public_id=uuid4(),
        slug=subject_slug,
        name=subject_name,
    )
    teacher = SimpleNamespace(
        id=teacher_id,
        min_grade=1,
        max_grade=10,
    )
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                one_or_none=lambda: (subject, teacher),
            )
        ),
        add=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    )
    citation_id = f"{subject_slug}-source"
    mcqs = [
        SimpleNamespace(
            hint="Use the numbers in the question.",
            citation_ids=[citation_id],
            question=f"Practice question {index}",
            options=[PracticeOptionData(id="A", text="Answer")],
            correct_option_id="A",
            explanation="This is the answer.",
        )
        for index in range(question_count)
    ]
    ai_call = AsyncMock(
        return_value=SimpleNamespace(
            status="completed",
            lesson_progress=SimpleNamespace(phase="completed"),
            mcqs=mcqs,
            citations=[{"source_id": citation_id}],
        )
    )
    monkeypatch.setattr("gurukul_be.services.practice.create_chat_run", ai_call)
    expected_response = object()
    monkeypatch.setattr(
        "gurukul_be.services.practice.get_attempt",
        AsyncMock(return_value=expected_response),
    )

    response = await create_attempt(
        cast(AsyncSession, session_db),
        SimpleNamespace(id=uuid4(), profile=None),
        PracticeAttemptCreate(
            subject_id=subject.public_id,
            grade_level=5,
            question_count=question_count,
        ),
    )

    attempt = session_db.add.call_args_list[0].args[0]
    assert response is expected_response
    ai_request = ai_call.await_args.args[0]
    assert ai_request.teacher_bot_id == teacher_id
    assert ai_request.subject_id == subject_id
    assert ai_request.messages[0].content == (
        f"Generate exactly {question_count} independent {subject_name} practice "
        "questions for grade 5."
    )
    assert ai_request.lesson_state["topic"] == (
        f"Grade 5 {subject_name} curriculum topics, concepts, and worked examples"
    )
    assert attempt.duration_seconds == question_count * 30
    assert attempt.expires_at - attempt.started_at == timedelta(
        seconds=question_count * 30
    )
    session_db.commit.assert_awaited_once()


def test_quiz_create_endpoint_returns_friendly_count_error() -> None:
    app.dependency_overrides[get_current_student] = lambda: cast(
        object, SimpleNamespace(id=uuid4())
    )
    app.dependency_overrides[get_db] = lambda: cast(AsyncSession, AsyncMock())
    try:
        response = client.post(
            "/api/v1/quiz/attempts",
            json={
                "subject_id": str(uuid4()),
                "grade_level": 4,
                "question_count": 11,
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "question_count"
    assert response.json()["errors"][0]["message"] == (
        "Choose a question count from 1 to 10."
    )


@pytest.mark.asyncio
async def test_subject_catalog_returns_persistent_uuid_ids() -> None:
    subject_id = uuid4()
    subject = SimpleNamespace(
        id="subject_math",
        public_id=subject_id,
        slug="mathematics",
        name="Mathematics",
        description="Math",
    )
    teacher = SimpleNamespace(
        id="teacher_math",
        display_name="Math Teacher",
        description="A math teacher",
        min_grade=1,
        max_grade=10,
        supported_languages=["en"],
        capabilities=["text_chat"],
    )
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(all=lambda: [(subject, teacher)])
        )
    )

    response = await list_subjects(cast(AsyncSession, session_db))

    assert response[0].id == subject_id
    assert response[0].teacher.subject_id == subject_id


@pytest.mark.asyncio
async def test_attempt_response_hides_correct_answer_and_hint_until_results() -> None:
    student_id = uuid4()
    subject_public_id = uuid4()
    now = datetime.now(UTC)
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=student_id,
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=4,
        duration_seconds=240,
        started_at=now,
        expires_at=now + timedelta(seconds=240),
        score=None,
    )
    question = PracticeQuestion(
        id=uuid4(),
        attempt_id=attempt.id,
        position=1,
        question="What is 2 + 3?",
        options=json.dumps(
            [
                {"id": "A", "text": "4"},
                {"id": "B", "text": "5"},
                {"id": "C", "text": "6"},
                {"id": "D", "text": "7"},
            ]
        ),
        correct_option_id="B",
        hint="Combine the two numbers.",
        explanation="Adding 2 and 3 gives 5.",
        citations="[]",
        selected_option_id=None,
        is_correct=None,
    )
    session_db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[attempt, subject_public_id, "Mathematics"]),
        scalars=AsyncMock(
            return_value=SimpleNamespace(all=lambda: [question])
        ),
    )

    response = await get_attempt(
        cast(AsyncSession, session_db),
        student_id,
        attempt.id,
    )

    assert response.questions[0].is_answered is False
    assert response.subject_id == subject_public_id
    assert response.duration_seconds == 240
    assert response.expires_at == now + timedelta(seconds=240)
    assert response.is_expired is False
    assert "correct_option_id" not in response.questions[0].model_dump()
    assert "hint" not in response.questions[0].model_dump()
    assert "explanation" not in response.questions[0].model_dump()
    attempt_query = session_db.scalar.call_args_list[0].args[0]
    assert "practice_attempts.student_id" in str(attempt_query)


@pytest.mark.asyncio
async def test_last_answer_completes_attempt_and_records_score() -> None:
    student_id = uuid4()
    now = datetime.now(UTC)
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=student_id,
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=1,
        duration_seconds=60,
        started_at=now,
        expires_at=now + timedelta(seconds=60),
        score=None,
    )
    question = PracticeQuestion(
        id=uuid4(),
        attempt_id=attempt.id,
        position=1,
        question="What is 2 + 3?",
        options=json.dumps(
            [
                {"id": "A", "text": "4"},
                {"id": "B", "text": "5"},
                {"id": "C", "text": "6"},
                {"id": "D", "text": "7"},
            ]
        ),
        correct_option_id="B",
        hint="Combine the two numbers.",
        explanation="Adding 2 and 3 gives 5.",
        citations="[]",
    )
    session_db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[attempt, question, 1, 1]),
        commit=AsyncMock(),
    )

    response = await submit_answer(
        cast(AsyncSession, session_db),
        student_id,
        attempt.id,
        PracticeAnswerCreate(question_id=question.id, option_id="B"),
    )

    assert response["attempt_completed"] is True
    assert response["score"] == 1
    assert question.is_correct is True
    assert attempt.status == "completed"
    session_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_results_reveal_correct_answer_after_attempt_completion() -> None:
    student_id = uuid4()
    subject_public_id = uuid4()
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=student_id,
        subject_id="subject_math",
        grade_level=5,
        status="completed",
        question_count=1,
        duration_seconds=60,
        started_at=datetime.now(UTC) - timedelta(seconds=5),
        expires_at=datetime.now(UTC) + timedelta(seconds=55),
        completed_by_timeout=False,
        score=1,
    )
    question = PracticeQuestion(
        id=uuid4(),
        attempt_id=attempt.id,
        position=1,
        question="What is 2 + 3?",
        options=json.dumps(
            [
                {"id": "A", "text": "4"},
                {"id": "B", "text": "5"},
                {"id": "C", "text": "6"},
                {"id": "D", "text": "7"},
            ]
        ),
        correct_option_id="B",
        hint="Combine the two numbers.",
        explanation="Adding 2 and 3 gives 5.",
        citations=json.dumps([{"source_id": "maths-source-1"}]),
        selected_option_id="B",
        is_correct=True,
    )
    session_db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[attempt, subject_public_id, "Mathematics"]),
        scalars=AsyncMock(
            return_value=SimpleNamespace(all=lambda: [question])
        ),
    )

    results = await get_results(
        cast(AsyncSession, session_db),
        student_id,
        attempt.id,
    )

    assert results.score == 1
    assert results.completed_by_timeout is False
    assert results.subject_id == subject_public_id
    assert results.results[0].correct_option_id == "B"
    assert results.results[0].explanation == "Adding 2 and 3 gives 5."
    assert results.results[0].citations == [{"source_id": "maths-source-1"}]


@pytest.mark.asyncio
async def test_results_are_unavailable_before_quiz_is_submitted() -> None:
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=uuid4(),
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=4,
        duration_seconds=240,
        started_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(seconds=240),
        score=None,
    )
    session_db = SimpleNamespace(scalar=AsyncMock(return_value=attempt))

    with pytest.raises(HTTPException) as error:
        await get_results(
            cast(AsyncSession, session_db),
            attempt.student_id,
            attempt.id,
        )

    assert error.value.status_code == 409
    session_db.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_single_submit_scores_answers_and_preserves_unanswered_questions() -> None:
    student_id = uuid4()
    now = datetime.now(UTC)
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=student_id,
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=2,
        duration_seconds=120,
        started_at=now - timedelta(seconds=30),
        expires_at=now + timedelta(seconds=90),
        score=None,
        completed_by_timeout=False,
    )
    questions = [
        PracticeQuestion(
            id=uuid4(),
            attempt_id=attempt.id,
            position=1,
            question="What is 2 + 3?",
            options=json.dumps(
                [
                    {"id": "A", "text": "4"},
                    {"id": "B", "text": "5"},
                    {"id": "C", "text": "6"},
                    {"id": "D", "text": "7"},
                ]
            ),
            correct_option_id="B",
            hint="Add the two numbers.",
            explanation="2 plus 3 is 5.",
            citations="[]",
        ),
        PracticeQuestion(
            id=uuid4(),
            attempt_id=attempt.id,
            position=2,
            question="What is 3 + 3?",
            options=json.dumps(
                [
                    {"id": "A", "text": "5"},
                    {"id": "B", "text": "6"},
                    {"id": "C", "text": "7"},
                    {"id": "D", "text": "8"},
                ]
            ),
            correct_option_id="B",
            hint="Add the two numbers.",
            explanation="3 plus 3 is 6.",
            citations="[]",
        ),
    ]
    session_db = SimpleNamespace(
        scalar=AsyncMock(
            side_effect=[attempt, attempt, uuid4(), "Mathematics"]
        ),
        scalars=AsyncMock(
            side_effect=[
                SimpleNamespace(all=lambda: questions),
                SimpleNamespace(all=lambda: questions),
            ]
        ),
        commit=AsyncMock(),
    )

    results = await submit_attempt(
        cast(AsyncSession, session_db),
        student_id,
        attempt.id,
        PracticeSubmitRequest(
            answers=[
                PracticeSubmittedAnswer(
                    question_id=questions[0].id,
                    option_id="B",
                )
            ]
        ),
    )

    assert attempt.status == "completed"
    assert attempt.score == 1
    assert results.score == 1
    assert results.answered_count == 1
    assert results.completed_by_timeout is False
    assert results.results[0].is_correct is True
    assert results.results[1].selected_option_id is None
    assert results.results[1].is_correct is None
    session_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_timeout_submit_is_only_accepted_after_server_expiry() -> None:
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=uuid4(),
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=1,
        duration_seconds=60,
        started_at=datetime.now(UTC) - timedelta(minutes=2),
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
        score=None,
    )
    session_db = SimpleNamespace(scalar=AsyncMock(return_value=attempt))

    with pytest.raises(HTTPException) as error:
        await submit_attempt(
            cast(AsyncSession, session_db),
            attempt.student_id,
            attempt.id,
            PracticeSubmitRequest(timed_out=False),
        )

    assert error.value.status_code == 409
    assert "Time is up" in str(error.value.detail)


@pytest.mark.asyncio
async def test_timeout_submission_finalizes_saved_answer_payload() -> None:
    student_id = uuid4()
    now = datetime.now(UTC)
    attempt = PracticeAttempt(
        id=uuid4(),
        student_id=student_id,
        subject_id="subject_math",
        grade_level=5,
        status="in_progress",
        question_count=1,
        duration_seconds=60,
        started_at=now - timedelta(minutes=2),
        expires_at=now - timedelta(minutes=1),
        score=None,
        completed_by_timeout=False,
    )
    question = PracticeQuestion(
        id=uuid4(),
        attempt_id=attempt.id,
        position=1,
        question="What is 2 + 3?",
        options=json.dumps(
            [
                {"id": "A", "text": "4"},
                {"id": "B", "text": "5"},
                {"id": "C", "text": "6"},
                {"id": "D", "text": "7"},
            ]
        ),
        correct_option_id="B",
        hint="Add the two numbers.",
        explanation="2 plus 3 is 5.",
        citations="[]",
    )
    session_db = SimpleNamespace(
        scalar=AsyncMock(
            side_effect=[attempt, attempt, uuid4(), "Mathematics"]
        ),
        scalars=AsyncMock(
            side_effect=[
                SimpleNamespace(all=lambda: [question]),
                SimpleNamespace(all=lambda: [question]),
            ]
        ),
        commit=AsyncMock(),
    )

    results = await submit_attempt(
        cast(AsyncSession, session_db),
        student_id,
        attempt.id,
        PracticeSubmitRequest(
            answers=[
                PracticeSubmittedAnswer(
                    question_id=question.id,
                    option_id="B",
                )
            ],
            timed_out=True,
        ),
    )

    assert attempt.status == "completed"
    assert attempt.completed_by_timeout is True
    assert results.completed_by_timeout is True
    assert results.score == 1


@pytest.mark.asyncio
async def test_create_attempt_rejects_subject_with_mismatched_teacher() -> None:
    session_db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                one_or_none=lambda: (
                    SimpleNamespace(id="subject_english", slug="english"),
                    SimpleNamespace(id="teacher_math", min_grade=1, max_grade=10),
                )
            )
        )
    )

    with pytest.raises(HTTPException) as error:
        await create_attempt(
            cast(AsyncSession, session_db),
            SimpleNamespace(id=uuid4(), profile=None),
            PracticeAttemptCreate(subject_id=uuid4(), grade_level=5),
        )

    assert error.value.status_code == 422
