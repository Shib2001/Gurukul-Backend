import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

import gurukul_be.api.v1.classroom as classroom_api
from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.integrations.ai_client import get_ai_http_client
from gurukul_be.main import app
from gurukul_be.models.classroom import (
    ClassroomMCQ,
    ClassroomMCQAnswer,
    ClassroomMessage,
    ClassroomSession,
)
from gurukul_be.models.identity import User
from gurukul_be.schemas.classroom import CreateMessageRequest
from gurukul_be.schemas.internal_ai import (
    AIChatContent,
    AIChatMessage,
    AIChatRunResponse,
    AIModelInfo,
    AIQuizOption,
    AIQuizQuestion,
    AISafetyResult,
    AIUsage,
    LessonProgress,
)
from gurukul_be.services.classroom import (
    IdempotencyKeyReuseError,
    LessonEndGenerationError,
    LessonEndNotAvailableError,
    LessonQuizPendingError,
    _apply_lesson_progress,
    _build_ai_request,
    _message_result,
    create_student_message,
    submit_mcq,
)

client = TestClient(app)


def test_teacher_message_audio_endpoint_returns_generated_mp3(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student_id = uuid4()
    session_id = uuid4()
    message_id = uuid4()
    classroom = SimpleNamespace(id=session_id)
    teacher_message = SimpleNamespace(
        id=message_id,
        content="Let’s learn about fractions.",
    )
    user = cast(User, SimpleNamespace(id=student_id))
    ai_client = cast(object, object())
    database = SimpleNamespace(scalar=AsyncMock(return_value=teacher_message))
    get_owned_session = AsyncMock(return_value=classroom)
    synthesize_speech = AsyncMock(return_value=b"generated-mp3")

    async def override_ai_http_client():
        yield ai_client

    monkeypatch.setattr(classroom_api, "_get_owned_session", get_owned_session)
    monkeypatch.setattr(classroom_api, "run_ai_speech", synthesize_speech)
    app.dependency_overrides[get_current_student] = lambda: user
    app.dependency_overrides[get_db] = lambda: cast(AsyncSession, database)
    app.dependency_overrides[get_ai_http_client] = override_ai_http_client
    try:
        response = client.post(
            f"/api/v1/classroom/sessions/{session_id}/messages/{message_id}/audio"
        )
        audio_schema = client.get("/openapi.json").json()["paths"][
            "/api/v1/classroom/sessions/{session_id}/messages/{message_id}/audio"
        ]["post"]["responses"]["200"]["content"]["audio/mpeg"]["schema"]
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_ai_http_client, None)

    assert response.status_code == 200
    assert response.content == b"generated-mp3"
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "private, no-store"
    assert audio_schema == {"type": "string", "format": "binary"}
    get_owned_session.assert_awaited_once()
    synthesize_speech.assert_awaited_once_with(
        teacher_message.content,
        ai_client,
    )


def test_teacher_message_audio_endpoint_hides_non_teacher_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = uuid4()
    message_id = uuid4()
    classroom = SimpleNamespace(id=session_id)
    user = cast(User, SimpleNamespace(id=uuid4()))
    database = SimpleNamespace(scalar=AsyncMock(return_value=None))

    async def override_ai_http_client():
        yield cast(object, object())

    monkeypatch.setattr(
        classroom_api,
        "_get_owned_session",
        AsyncMock(return_value=classroom),
    )
    app.dependency_overrides[get_current_student] = lambda: user
    app.dependency_overrides[get_db] = lambda: cast(AsyncSession, database)
    app.dependency_overrides[get_ai_http_client] = override_ai_http_client
    try:
        response = client.post(
            f"/api/v1/classroom/sessions/{session_id}/messages/{message_id}/audio"
        )
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_ai_http_client, None)

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_pending_quiz_check_only_selects_one_pending_mcq() -> None:
    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    session_db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                scalar_result(None),
                scalar_result(uuid4()),
            ]
        ),
        add=Mock(),
        flush=AsyncMock(),
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=5,
    )

    with pytest.raises(LessonQuizPendingError, match="Answer the current lesson quiz"):
        await create_student_message(
            cast(AsyncSession, session_db),
            User(id=classroom.student_id),
            classroom,
            "I am ready to continue.",
            "message-key-0001",
        )

    pending_mcq_query = session_db.execute.call_args_list[1].args[0]
    assert pending_mcq_query._limit_clause is not None
    session_db.add.assert_not_called()
    session_db.flush.assert_not_awaited()


def test_classroom_catalog() -> None:
    response = client.get("/api/v1/classroom/catalog")

    assert response.status_code == 200
    assert response.json() == {
        "status_code": 200,
        "message": "OK",
        "data": {
            "subject": "Mathematics",
            "teacher_name": "Math Teacher",
            "subjects": [
                {"subject": "Mathematics", "teacher_name": "Math Teacher"},
                {"subject": "Science", "teacher_name": "Science Teacher"},
                {"subject": "English", "teacher_name": "English Teacher"},
            ],
        },
    }


def test_science_session_request_routes_to_science_teacher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student = cast(User, SimpleNamespace(id=uuid4()))
    session_id = uuid4()
    classroom = SimpleNamespace(
        id=session_id,
        subject="Science",
        grade_level="5",
        teacher_name="Science Teacher",
        lesson_topic="Living Things",
        lesson_position=1,
        interaction_state="lesson",
        status="active",
    )
    get_or_create = AsyncMock(return_value=classroom)
    monkeypatch.setattr(classroom_api, "get_or_create_session", get_or_create)
    database = cast(AsyncSession, AsyncMock())
    app.dependency_overrides[get_current_student] = lambda: student
    app.dependency_overrides[get_db] = lambda: database
    try:
        response = client.post(
            "/api/v1/classroom/sessions",
            json={"subject": "Science", "grade_level": "5"},
        )
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["data"]["subject"] == "Science"
    assert response.json()["data"]["teacher_name"] == "Science Teacher"
    get_or_create.assert_awaited_once_with(database, student, "5", "Science")


def test_english_session_request_routes_to_english_teacher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student = cast(User, SimpleNamespace(id=uuid4()))
    session_id = uuid4()
    classroom = SimpleNamespace(
        id=session_id,
        subject="English",
        grade_level="5",
        teacher_name="English Teacher",
        lesson_topic="Writing Clear Sentences",
        lesson_position=1,
        interaction_state="lesson",
        status="active",
    )
    get_or_create = AsyncMock(return_value=classroom)
    monkeypatch.setattr(classroom_api, "get_or_create_session", get_or_create)
    database = cast(AsyncSession, AsyncMock())
    app.dependency_overrides[get_current_student] = lambda: student
    app.dependency_overrides[get_db] = lambda: database
    try:
        response = client.post(
            "/api/v1/classroom/sessions",
            json={"subject": "English", "grade_level": "5"},
        )
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["data"]["subject"] == "English"
    assert response.json()["data"]["teacher_name"] == "English Teacher"
    get_or_create.assert_awaited_once_with(database, student, "5", "English")


def test_classroom_turn_builds_the_shared_ai_request_contract() -> None:
    student_id = uuid4()
    user = User(
        id=student_id,
        email="student@example.com",
        email_normalized="student@example.com",
        roll_number="GUR-26-000042",
        display_name="A Student",
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=student_id,
        subject="Mathematics",
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=1,
        interaction_state="awaiting_resume",
    )
    student_message = AIChatMessage(
        role="user",
        content="How do I add unlike fractions?",
        created_at=datetime.now(UTC),
    )

    request = _build_ai_request(
        user,
        classroom,
        operation="lesson_turn",
        idempotency_key="classroom:test-turn",
        messages=[student_message],
    )

    assert request.student_context.grade_level == "5"
    assert request.operation == "lesson_turn"
    assert request.messages[-1].content == "How do I add unlike fractions?"
    assert request.lesson_state is not None


def test_science_classroom_turn_uses_science_agent_contract() -> None:
    student_id = uuid4()
    user = User(
        id=student_id,
        email="student@example.com",
        email_normalized="student@example.com",
        roll_number="GUR-26-000042",
        display_name="A Student",
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=student_id,
        subject="Science",
        grade_level="5",
        teacher_name="Science Teacher",
        lesson_topic="Living Things",
        lesson_position=1,
        interaction_state="awaiting_resume",
    )

    request = _build_ai_request(
        user,
        classroom,
        operation="lesson_turn",
        idempotency_key="science-greeting",
        messages=[
            AIChatMessage(
                role="user",
                content="What are living things?",
                created_at=datetime.now(UTC),
            )
        ],
    )

    assert request.subject_id == "subject_science"
    assert request.teacher_bot_id == "teacher_science"
    assert request.conversation_ref == str(classroom.id)
    assert request.lesson_state["topic"] == "Living Things"
    assert request.lesson_state["interaction_state"] == "awaiting_resume"


def test_english_classroom_turn_uses_english_agent_contract() -> None:
    student_id = uuid4()
    user = User(
        id=student_id,
        email="student@example.com",
        email_normalized="student@example.com",
        roll_number="GUR-26-000042",
        display_name="A Student",
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=student_id,
        subject="English",
        grade_level="5",
        teacher_name="English Teacher",
        lesson_topic="Writing Clear Sentences",
        lesson_position=1,
    )

    request = _build_ai_request(
        user,
        classroom,
        operation="lesson_turn",
        idempotency_key="english-turn",
        messages=[
            AIChatMessage(
                role="user",
                content="How do I write a clear sentence?",
                created_at=datetime.now(UTC),
            )
        ],
    )

    assert request.subject_id == "subject_english"
    assert request.teacher_bot_id == "teacher_english"
    assert request.conversation_ref == str(classroom.id)
    assert request.lesson_state["topic"] == "Writing Clear Sentences"


@pytest.mark.parametrize(
    ("logical_route", "expected_topic", "expected_position"),
    [
        ("off_topic_fallback", "Fractions", 3),
        ("tutoring_standard", "Adding fractions", 4),
    ],
)
def test_off_topic_fallback_does_not_advance_lesson(
    logical_route: str,
    expected_topic: str,
    expected_position: int,
) -> None:
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=3,
    )
    response = AIChatRunResponse(
        contract_version="2026-01",
        run_id="run_test",
        status="completed",
        content=AIChatContent(text="Try asking about this lesson.", format="text"),
        safety=AISafetyResult(status="allowed"),
        usage=AIUsage(input_tokens=0, output_tokens=0),
        model=AIModelInfo(logical_route=logical_route),
        lesson_progress=LessonProgress(
            topic="Adding fractions",
            phase="teaching",
            understanding="unclear",
            next_action="clarify",
        ),
    )

    _apply_lesson_progress(classroom, response)

    assert classroom.lesson_topic == expected_topic
    assert classroom.lesson_position == expected_position


def test_interruption_pauses_lesson_progress_until_resume() -> None:
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=3,
        interaction_state="lesson",
    )
    interruption_response = AIChatRunResponse(
        contract_version="2026-01",
        run_id="run_interruption",
        status="completed",
        content=AIChatContent(text="Here is the answer.", format="text"),
        safety=AISafetyResult(status="allowed"),
        usage=AIUsage(input_tokens=0, output_tokens=0),
        model=AIModelInfo(logical_route="tutoring_standard"),
        lesson_progress=LessonProgress(
            topic="Decimals",
            phase="teaching",
            understanding="unclear",
            next_action="clarify",
        ),
        interaction_state="awaiting_resume",
    )

    _apply_lesson_progress(classroom, interruption_response)

    assert classroom.interaction_state == "awaiting_resume"
    assert classroom.lesson_topic == "Fractions"
    assert classroom.lesson_position == 3

    resume_response = interruption_response.model_copy(
        update={
            "run_id": "run_resume",
            "interaction_state": "lesson",
            "lesson_progress": LessonProgress(
                topic="Fractions",
                phase="teaching",
                understanding="not_assessed",
                next_action="continue",
            ),
        }
    )
    _apply_lesson_progress(classroom, resume_response)

    assert classroom.interaction_state == "lesson"
    assert classroom.lesson_topic == "Fractions"
    assert classroom.lesson_position == 4


def test_completed_lesson_does_not_advance_until_quiz_is_answered() -> None:
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=2,
    )
    response = AIChatRunResponse(
        contract_version="2026-01",
        run_id="run_test",
        status="completed",
        content=AIChatContent(text="Lesson complete.", format="text"),
        safety=AISafetyResult(status="allowed"),
        usage=AIUsage(input_tokens=0, output_tokens=0),
        model=AIModelInfo(logical_route="tutoring_standard"),
        lesson_progress=LessonProgress(
            topic="Fractions",
            phase="completed",
            understanding="correct",
            next_action="complete",
        ),
        mcqs=[
            AIQuizQuestion(
                question=f"Question {index}?",
                options=[
                    AIQuizOption(id="A", text="Correct"),
                    AIQuizOption(id="B", text="Other"),
                    AIQuizOption(id="C", text="Other"),
                    AIQuizOption(id="D", text="Other"),
                ],
                correct_option_id="A",
                explanation="Because the lesson says so.",
                citation_ids=["source-1"],
            )
            for index in range(1, 5)
        ],
    )

    _apply_lesson_progress(classroom, response)

    assert classroom.lesson_position == 2


def test_public_quiz_message_does_not_expose_answer_key() -> None:
    message = ClassroomMessage(
        id=uuid4(),
        role="teacher",
        citations="[]",
        content="Lesson complete.",
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=2,
    )
    mcq = ClassroomMCQ(
        id=uuid4(),
        session_id=classroom.id,
        question="What is one half as a decimal?",
        options=(
            '[{"id":"A","text":"0.5"},{"id":"B","text":"2"},'
            '{"id":"C","text":"0.25"},{"id":"D","text":"1"}]'
        ),
        status="answered",
        correct_option_id="A",
        explanation="One half is 0.5.",
    )
    answer = ClassroomMCQAnswer(
        mcq_id=mcq.id,
        student_id=classroom.student_id,
        selected_option_id="A",
        is_correct=True,
    )

    result = _message_result(message, classroom, [mcq], {mcq.id: answer})

    assert result["mcqs"] == [
        {
            "id": mcq.id,
            "question": mcq.question,
            "options": [
                {"id": "A", "text": "0.5"},
                {"id": "B", "text": "2"},
                {"id": "C", "text": "0.25"},
                {"id": "D", "text": "1"},
            ],
            "status": "answered",
            "selected_option_id": "A",
            "is_correct": True,
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["End lesson!", "end the lesson"])
async def test_end_lesson_command_saves_ai_quiz_at_position_five(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    import gurukul_be.services.classroom as classroom_service

    student_id = uuid4()
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=student_id,
        subject="Mathematics",
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=5,
    )
    ai_response = AIChatRunResponse(
        contract_version="2026-01",
        run_id="run_test",
        status="completed",
        content=AIChatContent(text="Lesson complete.", format="text"),
        safety=AISafetyResult(status="allowed"),
        usage=AIUsage(input_tokens=10, output_tokens=20),
        model=AIModelInfo(logical_route="tutoring_standard"),
        lesson_progress=LessonProgress(
            topic="Fractions",
            phase="completed",
            understanding="correct",
            next_action="complete",
        ),
        mcqs=[
            AIQuizQuestion(
                question=f"Question {index}?",
                options=[
                    AIQuizOption(id="A", text="Correct"),
                    AIQuizOption(id="B", text="Other"),
                    AIQuizOption(id="C", text="Other"),
                    AIQuizOption(id="D", text="Other"),
                ],
                correct_option_id="A",
                explanation="Supported by the lesson source.",
                citation_ids=["source-1"],
            )
            for index in range(1, 5)
        ],
    )
    ai_call = AsyncMock(return_value=ai_response)
    monkeypatch.setattr(classroom_service, "create_chat_run", ai_call)

    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    student_message: list[ClassroomMessage] = []
    added: list[object] = []

    def add(entity: object) -> None:
        if isinstance(entity, (ClassroomMessage, ClassroomMCQ)) and entity.id is None:
            entity.id = uuid4()
        if isinstance(entity, ClassroomMessage) and entity.created_at is None:
            entity.created_at = datetime.now(UTC)
        added.append(entity)
        if isinstance(entity, ClassroomMessage) and entity.role == "student":
            student_message.append(entity)

    def add_all(entities: list[object]) -> None:
        for entity in entities:
            add(entity)

    def history_rows() -> SimpleNamespace:
        return SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: student_message)
        )

    session_db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                scalar_result(None),
                scalar_result(None),
                history_rows(),
            ]
        ),
        add=Mock(side_effect=add),
        add_all=Mock(side_effect=add_all),
        flush=AsyncMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    session = cast(AsyncSession, session_db)

    result = await create_student_message(
        session,
        User(id=student_id),
        classroom,
        command,
        "message-key-0001",
    )

    ai_call.assert_awaited_once()
    ai_call_result = ai_call.await_args
    assert ai_call_result is not None
    request = ai_call_result.args[0]
    assert request.lesson_state is not None
    assert request.lesson_state["end_lesson_requested"] is True
    saved_mcqs = [entity for entity in added if isinstance(entity, ClassroomMCQ)]
    assert len(saved_mcqs) == 4
    assert all(mcq.correct_option_id == "A" for mcq in saved_mcqs)
    assert len(result["mcqs"]) == 4
    assert all("correct_option_id" not in mcq for mcq in result["mcqs"])
    assert classroom.lesson_position == 5
    session_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_end_lesson_command_is_rejected_before_position_five() -> None:
    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    session = AsyncMock()
    session.execute.side_effect = [
        scalar_result(None),
        scalar_result(None),
    ]
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=4,
    )

    with pytest.raises(
        LessonEndNotAvailableError,
        match="once lesson position reaches 5.*Current position: 4",
    ):
        await create_student_message(
            session,
            User(id=classroom.student_id),
            classroom,
            "end lesson",
            "message-key-0001",
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_end_lesson_command_reports_when_ai_does_not_finish_quiz(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import gurukul_be.services.classroom as classroom_service

    student_id = uuid4()
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=student_id,
        subject="Mathematics",
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=5,
    )
    incomplete_response = AIChatRunResponse(
        contract_version="2026-01",
        run_id="run_test",
        status="completed",
        content=AIChatContent(text="Let's continue.", format="text"),
        safety=AISafetyResult(status="allowed"),
        usage=AIUsage(input_tokens=10, output_tokens=20),
        model=AIModelInfo(logical_route="tutoring_standard"),
        lesson_progress=LessonProgress(
            topic="Fractions",
            phase="teaching",
            understanding="unclear",
            next_action="clarify",
        ),
    )
    monkeypatch.setattr(
        classroom_service,
        "create_chat_run",
        AsyncMock(return_value=incomplete_response),
    )

    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    history_message = SimpleNamespace(
        role="student",
        content="end lesson",
        created_at=datetime.now(UTC),
    )
    history_rows = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [history_message])
    )
    session_db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                scalar_result(None),
                scalar_result(None),
                history_rows,
            ]
        ),
        add=Mock(),
        add_all=Mock(),
        flush=AsyncMock(),
        rollback=AsyncMock(),
        commit=AsyncMock(),
    )
    session = cast(AsyncSession, session_db)

    with (
        caplog.at_level(logging.WARNING, logger="gurukul_be.services.classroom"),
        pytest.raises(LessonEndGenerationError, match="couldn't generate"),
    ):
        await create_student_message(
            session,
            User(id=student_id),
            classroom,
            "end lesson",
            "message-key-0001",
        )

    session_db.rollback.assert_awaited_once()
    session_db.commit.assert_not_awaited()
    assert "AI did not complete a requested classroom lesson" in caplog.text
    assert "phase=teaching" in caplog.text
    assert "mcq_count=0" in caplog.text


@pytest.mark.parametrize(
    ("error_type", "message", "expected_status"),
    [
        (
            LessonEndNotAvailableError,
            (
                "You can end the lesson once lesson position reaches 5. "
                "Current position: 4."
            ),
            409,
        ),
        (
            LessonEndGenerationError,
            "The AI couldn't generate the lesson quiz.",
            502,
        ),
    ],
)
@pytest.mark.asyncio
async def test_end_lesson_errors_are_returned_with_actionable_http_status(
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
    message: str,
    expected_status: int,
) -> None:
    import gurukul_be.api.v1.classroom as classroom_api

    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=4,
    )
    monkeypatch.setattr(
        classroom_api,
        "_get_owned_session",
        AsyncMock(return_value=classroom),
    )
    monkeypatch.setattr(
        classroom_api,
        "create_student_message",
        AsyncMock(side_effect=error_type(message)),
    )

    with pytest.raises(HTTPException) as raised:
        await classroom_api.send_message(
            classroom.id,
            CreateMessageRequest(
                message="end lesson",
                idempotency_key="message-key-0001",
            ),
            User(id=classroom.student_id),
            cast(AsyncSession, AsyncMock()),
        )

    assert raised.value.status_code == expected_status
    assert raised.value.detail == message


@pytest.mark.asyncio
async def test_last_mcq_scores_quiz_and_advances_lesson_once() -> None:
    student_id = uuid4()
    session_id = uuid4()
    message_id = uuid4()
    mcq_ids = [uuid4() for _ in range(4)]
    classroom = ClassroomSession(
        id=session_id,
        student_id=student_id,
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=2,
    )
    mcqs = [
        ClassroomMCQ(
            id=mcq_id,
            session_id=session_id,
            message_id=message_id,
            options='[{"id":"A","text":"0.5"},{"id":"B","text":"0.25"},'
            '{"id":"C","text":"1"},{"id":"D","text":"2"}]',
            correct_option_id="A",
            explanation="The lesson explains this.",
            status="answered" if index < 3 else "pending",
        )
        for index, mcq_id in enumerate(mcq_ids)
    ]
    answer_rows = [
        ClassroomMCQAnswer(
            mcq_id=mcq_ids[index],
            student_id=student_id,
            selected_option_id="A",
            is_correct=index != 1,
        )
        for index in range(4)
    ]

    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    def rows_result(values: Sequence[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: values)
        )

    session = cast(AsyncSession, SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                scalar_result(classroom),
                scalar_result(mcqs[-1]),
                scalar_result(None),
                scalar_result(None),
                rows_result(mcqs),
                rows_result(answer_rows),
            ]
        ),
        add=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    ))

    result = await submit_mcq(
        session,
        User(id=student_id),
        session_id,
        mcq_ids[-1],
        "A",
        "answer-key-0001",
    )

    assert result["quiz_completed"] is True
    assert result["correct_answers"] == 3
    assert result["total_questions"] == 4
    assert result["next_lesson_position"] == 3
    assert classroom.lesson_position == 3
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_repeated_mcq_answer_does_not_advance_lesson_twice() -> None:
    student_id = uuid4()
    session_id = uuid4()
    mcq_id = uuid4()
    classroom = ClassroomSession(
        id=session_id,
        student_id=student_id,
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=3,
    )
    answer = ClassroomMCQAnswer(
        mcq_id=mcq_id,
        student_id=student_id,
        selected_option_id="A",
        is_correct=True,
        idempotency_key="answer-key-0001",
    )
    mcq = ClassroomMCQ(
        id=mcq_id,
        session_id=session_id,
        message_id=uuid4(),
        options='[{"id":"A","text":"0.5"},{"id":"B","text":"0.25"},'
        '{"id":"C","text":"1"},{"id":"D","text":"2"}]',
        correct_option_id="A",
        explanation="The lesson explains this.",
        status="answered",
    )

    def scalar_result(value: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    def rows_result(values: Sequence[object]) -> SimpleNamespace:
        return SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: values)
        )

    session = cast(AsyncSession, SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                scalar_result(classroom),
                scalar_result(mcq),
                scalar_result(answer),
                scalar_result(answer),
                rows_result([mcq]),
                rows_result([answer]),
            ]
        ),
        add=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    ))

    result = await submit_mcq(
        session,
        User(id=student_id),
        session_id,
        mcq_id,
        "A",
        "answer-key-0001",
    )

    assert result["quiz_completed"] is True
    assert result["correct_answers"] == 1
    assert result["next_lesson_position"] == 3
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reusing_idempotency_key_for_different_message_is_rejected() -> None:
    existing_message = SimpleNamespace(
        role="student",
        content="Who is the prime minister of Nagaland?",
    )
    session = AsyncMock()
    session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: existing_message
    )
    classroom = ClassroomSession(
        id=uuid4(),
        student_id=uuid4(),
        grade_level="7",
        lesson_topic="Ratio, Proportion and Percentage",
        lesson_position=2,
    )
    user = User(id=classroom.student_id)

    with pytest.raises(IdempotencyKeyReuseError, match="different message"):
        await create_student_message(
            session,
            user,
            classroom,
            "What is the chemical formula of water?",
            "same-key-for-both",
        )

    session.flush.assert_not_awaited()
