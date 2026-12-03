from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gurukul_be.main import app
from gurukul_be.models.classroom import ClassroomSession
from gurukul_be.models.identity import User
from gurukul_be.schemas.internal_ai import (
    AIChatContent,
    AIChatMessage,
    AIChatRunResponse,
    AIModelInfo,
    AISafetyResult,
    AIUsage,
    LessonProgress,
)
from gurukul_be.services.classroom import (
    _apply_lesson_progress,
    _build_ai_request,
)

client = TestClient(app)


def test_classroom_catalog() -> None:
    response = client.get("/api/v1/classroom/catalog")

    assert response.status_code == 200
    assert response.json() == {
        "status_code": 200,
        "message": "OK",
        "data": {
            "subject": "Mathematics",
            "teacher_name": "Math Teacher",
        },
    }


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
        grade_level="5",
        lesson_topic="Fractions",
        lesson_position=1,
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
    assert request.lesson_state["topic"] == "Fractions"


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
