from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.api.v1.auth import get_current_student
from gurukul_be.db.session import get_db
from gurukul_be.main import app
from gurukul_be.services.dashboard import get_marks_analytics, list_current_lessons

client = TestClient(app)


@pytest.mark.asyncio
async def test_current_lessons_returns_latest_teacher_message_per_subject() -> None:
    student_id = uuid4()
    math_session = SimpleNamespace(
        id=uuid4(),
        student_id=student_id,
        subject="Mathematics",
        lesson_topic="Equivalent fractions",
        lesson_position=3,
        updated_at=datetime(2026, 12, 12, tzinfo=UTC),
    )
    science_session = SimpleNamespace(
        id=uuid4(),
        student_id=student_id,
        subject="Science",
        lesson_topic="States of matter",
        lesson_position=2,
        updated_at=datetime(2026, 12, 11, tzinfo=UTC),
    )
    math_message = SimpleNamespace(
        session_id=math_session.id,
        content="  Equivalent fractions show the same amount. \n Try one now. ",
        created_at=datetime(2026, 12, 12, 9, tzinfo=UTC),
    )
    science_message = SimpleNamespace(
        session_id=science_session.id,
        content="Heating changes particle motion.",
        created_at=datetime(2026, 12, 11, 9, tzinfo=UTC),
    )
    session_db = SimpleNamespace(
        scalars=AsyncMock(
            side_effect=[
                SimpleNamespace(all=lambda: [math_session, science_session]),
                SimpleNamespace(all=lambda: [math_message, science_message]),
            ]
        )
    )

    lessons = await list_current_lessons(
        cast(AsyncSession, session_db),
        student_id,
    )

    assert [(lesson.subject_slug, lesson.lesson_topic) for lesson in lessons] == [
        ("mathematics", "Equivalent fractions"),
        ("science", "States of matter"),
    ]
    assert lessons[0].summary == (
        "Equivalent fractions show the same amount. Try one now."
    )
    assert lessons[0].learned_at == math_message.created_at
    assert "classroom_sessions.student_id" in str(
        session_db.scalars.await_args_list[0].args[0]
    )


@pytest.mark.asyncio
async def test_marks_analytics_aggregates_practice_and_classroom_marks() -> None:
    student_id = uuid4()
    session_db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(
                    all=lambda: [
                        (
                            "mathematics",
                            datetime(2026, 12, 8, 10, tzinfo=UTC),
                            4,
                            5,
                        ),
                        (
                            "english",
                            datetime(2026, 12, 9, 10, tzinfo=UTC),
                            8,
                            10,
                        ),
                    ]
                ),
                SimpleNamespace(
                    all=lambda: [
                        (
                            "Mathematics",
                            datetime(2026, 12, 8, 11, tzinfo=UTC),
                            True,
                        ),
                        (
                            "English",
                            datetime(2026, 12, 9, 11, tzinfo=UTC),
                            False,
                        ),
                    ]
                ),
                SimpleNamespace(
                    all=lambda: [
                        ("mathematics", 10, 20, 8),
                        ("english", 1, 20, 2),
                    ]
                ),
                SimpleNamespace(
                    all=lambda: [
                        ("Mathematics", 0, 1, 1),
                        ("English", 0, 1, 1),
                    ]
                ),
            ]
        )
    )

    analytics = await get_marks_analytics(
        cast(AsyncSession, session_db),
        student_id,
        "weekly",
        today=date(2026, 12, 12),
    )

    math = next(
        item for item in analytics.subjects if item.subject_slug == "mathematics"
    )
    english = next(
        item for item in analytics.subjects if item.subject_slug == "english"
    )
    assert [point.label for point in math.points] == [
        "Mon",
        "Tue",
        "Wed",
        "Thu",
        "Fri",
        "Sat",
        "Sun",
    ]
    assert math.points[1].marks == 83
    assert math.points[1].assessment_count == 2
    assert english.points[2].marks == 73
    assert english.points[0].marks is None
    assert analytics.overall_average == 26
    assert analytics.overall_assessment_count == 12


def test_dashboard_routes_require_authentication_and_validate_period() -> None:
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "/api/v1/dashboard/current-lessons" in paths
    assert "/api/v1/dashboard/marks" in paths

    unauthorized = client.get("/api/v1/dashboard/current-lessons")
    app.dependency_overrides[get_current_student] = lambda: SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_db] = lambda: cast(AsyncSession, AsyncMock())
    try:
        invalid_period = client.get(
            "/api/v1/dashboard/marks",
            params={"period": "yearly"},
        )
    finally:
        app.dependency_overrides.pop(get_current_student, None)
        app.dependency_overrides.pop(get_db, None)

    assert unauthorized.status_code == 401
    assert invalid_period.status_code == 422
