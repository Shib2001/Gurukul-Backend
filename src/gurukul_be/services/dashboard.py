from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gurukul_be.models.chat import Subject
from gurukul_be.models.classroom import (
    ClassroomMCQ,
    ClassroomMCQAnswer,
    ClassroomMessage,
    ClassroomSession,
)
from gurukul_be.models.identity import User
from gurukul_be.models.practice import PracticeAttempt
from gurukul_be.schemas.dashboard import (
    CurrentLessonData,
    MarkPointData,
    MarksAnalyticsData,
    ReportCardData,
    ReportCardStudentData,
    ReportCardSubjectData,
    SubjectMarksData,
)

SUBJECTS = (
    ("mathematics", "Mathematics"),
    ("science", "Science"),
    ("english", "English"),
)


async def list_current_lessons(
    session: AsyncSession,
    student_id: UUID,
) -> list[CurrentLessonData]:
    classrooms = list(
        (
            await session.scalars(
                select(ClassroomSession)
                .where(ClassroomSession.student_id == student_id)
                .order_by(ClassroomSession.updated_at.desc())
            )
        ).all()
    )
    if not classrooms:
        return []

    classroom_by_id = {classroom.id: classroom for classroom in classrooms}
    messages = list(
        (
            await session.scalars(
                select(ClassroomMessage)
                .where(
                    ClassroomMessage.session_id.in_(classroom_by_id),
                    ClassroomMessage.role == "teacher",
                    ClassroomMessage.status == "completed",
                )
                .order_by(ClassroomMessage.created_at.desc())
            )
        ).all()
    )
    latest_message_by_session: dict[UUID, ClassroomMessage] = {}
    for message in messages:
        latest_message_by_session.setdefault(message.session_id, message)

    seen_subjects: set[str] = set()
    lessons: list[CurrentLessonData] = []
    for classroom in classrooms:
        subject_slug = classroom.subject.casefold()
        if subject_slug == "maths":
            subject_slug = "mathematics"
        if subject_slug not in {slug for slug, _ in SUBJECTS}:
            continue
        if subject_slug in seen_subjects:
            continue
        message = latest_message_by_session.get(classroom.id)
        if message is None:
            continue
        seen_subjects.add(subject_slug)
        normalized_summary = " ".join(message.content.split())
        if len(normalized_summary) > 320:
            normalized_summary = normalized_summary[:317].rsplit(" ", 1)[0] + "..."
        subject_name = dict(SUBJECTS)[subject_slug]
        lessons.append(
            CurrentLessonData(
                session_id=classroom.id,
                subject_slug=subject_slug,
                subject_name=subject_name,
                lesson_topic=classroom.lesson_topic,
                lesson_position=classroom.lesson_position,
                summary=normalized_summary,
                learned_at=message.created_at,
            )
        )
    return lessons


def _period_buckets(
    period: Literal["weekly", "monthly"],
    today: date,
) -> list[tuple[date, str]]:
    if period == "weekly":
        first_day = today - timedelta(days=today.weekday())
        return [
            (
                first_day + timedelta(days=offset),
                (first_day + timedelta(days=offset)).strftime("%a"),
            )
            for offset in range(7)
        ]

    month = today.month
    year = today.year
    buckets: list[tuple[date, str]] = []
    for _ in range(6):
        month_start = date(year, month, 1)
        buckets.append((month_start, month_start.strftime("%b")))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(buckets))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _bucket_date(
    timestamp: datetime,
    period: Literal["weekly", "monthly"],
) -> date:
    utc_date = _as_utc(timestamp).date()
    if period == "weekly":
        return utc_date
    return utc_date.replace(day=1)


async def get_marks_analytics(
    session: AsyncSession,
    student_id: UUID,
    period: Literal["weekly", "monthly"],
    *,
    today: date | None = None,
) -> MarksAnalyticsData:
    buckets = _period_buckets(period, today or datetime.now(UTC).date())
    start_date = buckets[0][0]
    last_bucket = buckets[-1][0]
    if period == "weekly":
        end_date = last_bucket + timedelta(days=1)
    elif last_bucket.month == 12:
        end_date = date(last_bucket.year + 1, 1, 1)
    else:
        end_date = date(last_bucket.year, last_bucket.month + 1, 1)
    start_at = datetime.combine(start_date, time.min, tzinfo=UTC)
    end_at = datetime.combine(end_date, time.min, tzinfo=UTC)

    practice_timestamp = func.coalesce(
        PracticeAttempt.completed_at,
        PracticeAttempt.created_at,
    )
    practice_rows = (
        await session.execute(
            select(
                Subject.slug,
                practice_timestamp,
                PracticeAttempt.score,
                PracticeAttempt.question_count,
            )
            .join(Subject, Subject.id == PracticeAttempt.subject_id)
            .where(
                PracticeAttempt.student_id == student_id,
                PracticeAttempt.status == "completed",
                PracticeAttempt.score.is_not(None),
                practice_timestamp >= start_at,
                practice_timestamp < end_at,
            )
        )
    ).all()
    classroom_rows = (
        await session.execute(
            select(
                ClassroomSession.subject,
                ClassroomMCQAnswer.created_at,
                ClassroomMCQAnswer.is_correct,
            )
            .join(
                ClassroomMCQ,
                ClassroomMCQ.id == ClassroomMCQAnswer.mcq_id,
            )
            .join(
                ClassroomSession,
                ClassroomSession.id == ClassroomMCQ.session_id,
            )
            .where(
                ClassroomMCQAnswer.student_id == student_id,
                ClassroomMCQAnswer.created_at >= start_at,
                ClassroomMCQAnswer.created_at < end_at,
            )
        )
    ).all()
    all_time_practice_rows = (
        await session.execute(
            select(
                Subject.slug,
                func.sum(PracticeAttempt.score),
                func.sum(PracticeAttempt.question_count),
                func.count(PracticeAttempt.id),
            )
            .join(Subject, Subject.id == PracticeAttempt.subject_id)
            .where(
                PracticeAttempt.student_id == student_id,
                PracticeAttempt.status == "completed",
                PracticeAttempt.score.is_not(None),
            )
            .group_by(Subject.slug)
        )
    ).all()
    all_time_classroom_rows = (
        await session.execute(
            select(
                ClassroomSession.subject,
                func.sum(cast(ClassroomMCQAnswer.is_correct, Integer)),
                func.count(ClassroomMCQAnswer.id),
                func.count(ClassroomMCQAnswer.id),
            )
            .join(
                ClassroomMCQ,
                ClassroomMCQ.id == ClassroomMCQAnswer.mcq_id,
            )
            .join(
                ClassroomSession,
                ClassroomSession.id == ClassroomMCQ.session_id,
            )
            .where(ClassroomMCQAnswer.student_id == student_id)
            .group_by(ClassroomSession.subject)
        )
    ).all()

    bucket_points: dict[tuple[str, date], list[int]] = defaultdict(lambda: [0, 0, 0])
    all_time_by_subject: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    all_time_assessment_count = 0
    for slug, correct, total, assessment_count in all_time_practice_rows:
        normalized_slug = str(slug).casefold()
        if normalized_slug not in {subject_slug for subject_slug, _ in SUBJECTS}:
            continue
        all_time_by_subject[normalized_slug][0] += (
            int(correct) if correct is not None else 0
        )
        all_time_by_subject[normalized_slug][1] += (
            int(total) if total is not None else 0
        )
        all_time_assessment_count += (
            int(assessment_count) if assessment_count is not None else 0
        )
    for slug, correct, total, assessment_count in all_time_classroom_rows:
        normalized_slug = str(slug).casefold()
        if normalized_slug == "maths":
            normalized_slug = "mathematics"
        if normalized_slug not in {subject_slug for subject_slug, _ in SUBJECTS}:
            continue
        all_time_by_subject[normalized_slug][0] += (
            int(correct) if correct is not None else 0
        )
        all_time_by_subject[normalized_slug][1] += (
            int(total) if total is not None else 0
        )
        all_time_assessment_count += (
            int(assessment_count) if assessment_count is not None else 0
        )
    for slug, timestamp, score, question_count in practice_rows:
        if score is None:
            continue
        normalized_slug = (
            "mathematics" if slug == "mathematics" else str(slug).casefold()
        )
        if normalized_slug not in {subject_slug for subject_slug, _ in SUBJECTS}:
            continue
        key = (normalized_slug, _bucket_date(timestamp, period))
        bucket_points[key][0] += int(score)
        bucket_points[key][1] += int(question_count)
        bucket_points[key][2] += 1

    for slug, timestamp, is_correct in classroom_rows:
        normalized_slug = str(slug).casefold()
        if normalized_slug == "maths":
            normalized_slug = "mathematics"
        if normalized_slug not in {subject_slug for subject_slug, _ in SUBJECTS}:
            continue
        correct = int(bool(is_correct))
        key = (normalized_slug, _bucket_date(timestamp, period))
        bucket_points[key][0] += correct
        bucket_points[key][1] += 1
        bucket_points[key][2] += 1

    subjects: list[SubjectMarksData] = []
    for slug, name in SUBJECTS:
        points = []
        for bucket_start, label in buckets:
            correct, total, assessment_count = bucket_points[(slug, bucket_start)]
            points.append(
                MarkPointData(
                    period_start=bucket_start,
                    label=label,
                    marks=int(correct * 100 / total + 0.5) if total else None,
                    assessment_count=assessment_count,
                )
            )
        subjects.append(
            SubjectMarksData(
                subject_slug=slug,
                subject_name=name,
                points=points,
            )
        )

    subject_averages = [
        correct * 100 / total
        for correct, total in all_time_by_subject.values()
        if total
    ]
    return MarksAnalyticsData(
        period=period,
        subjects=subjects,
        overall_average=(
            int(sum(subject_averages) / len(subject_averages) + 0.5)
            if subject_averages
            else None
        ),
        overall_assessment_count=all_time_assessment_count,
    )


def _report_grade(average: int | None) -> str | None:
    if average is None:
        return None
    if average >= 90:
        return "A+"
    if average >= 80:
        return "A"
    if average >= 70:
        return "B"
    if average >= 60:
        return "C"
    if average >= 50:
        return "D"
    return "F"


def _report_improvement_note(subjects: list[ReportCardSubjectData]) -> str:
    ranked_subjects = sorted(
        (
            subject
            for subject in subjects
            if subject.period_average is not None
        ),
        key=lambda subject: subject.period_average
        if subject.period_average is not None
        else 0,
    )
    if not ranked_subjects:
        return "Complete a few quizzes to get guidance on what to practice next."

    focus_subjects = ranked_subjects[:2]
    names = " and ".join(subject.subject_name for subject in focus_subjects)
    average = sum(
        subject.period_average
        for subject in focus_subjects
        if subject.period_average is not None
    ) / len(focus_subjects)
    if average >= 80:
        return (
            f"You're building strong results. Keep practicing {names} to maintain "
            "your progress."
        )
    return (
        f"Give {names} a little extra practice. Revisiting recent lessons and "
        "trying a few more questions can help strengthen your marks."
    )


async def get_report_card(
    session: AsyncSession,
    student: User,
    period: Literal["weekly", "monthly"],
    *,
    today: date | None = None,
) -> ReportCardData:
    analytics = await get_marks_analytics(session, student.id, period, today=today)
    report_subjects: list[ReportCardSubjectData] = []
    assessment_count = 0
    for subject in analytics.subjects:
        assessed_points = [point for point in subject.points if point.marks is not None]
        period_average = (
            int(
                sum(point.marks for point in assessed_points if point.marks is not None)
                / len(assessed_points)
                + 0.5
            )
            if assessed_points
            else None
        )
        assessment_count += sum(point.assessment_count for point in subject.points)
        report_subjects.append(
            ReportCardSubjectData(
                **subject.model_dump(),
                period_average=period_average,
            )
        )

    return ReportCardData(
        period=period,
        student=ReportCardStudentData(
            display_name=student.display_name,
            grade_level=student.profile.grade_level if student.profile else None,
            roll_number=student.roll_number,
        ),
        subjects=report_subjects,
        improvement_note=_report_improvement_note(report_subjects),
        overall_average=analytics.overall_average,
        overall_grade=_report_grade(analytics.overall_average),
        assessment_count=assessment_count,
    )
