"""User service: profile, stats, and activity management."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mongodb import get_mongo_db
from src.db.mysql import (
    ClassInfo,
    ClassStudent,
    Course,
    LessonPlan,
    TeacherExtended,
    TimeTable,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def get_teaching_stats(
    session: AsyncSession, teacher_id: str,
) -> dict[str, Any]:
    """Get aggregated teaching statistics.

    Args:
        session: SQLAlchemy async session.
        teacher_id: Teacher ID.

    Returns:
        Dict with student_count, total_lessons, course_count, etc.
    """
    # Course count
    course_result = await session.execute(
        select(func.count()).select_from(Course).where(
            Course.teacher_id == teacher_id
        )
    )
    course_count = course_result.scalar() or 0

    # Student count (from class_students)
    student_result = await session.execute(
        select(func.count(func.distinct(ClassStudent.student_id))).select_from(
            ClassStudent
        ).join(ClassInfo, ClassStudent.class_id == ClassInfo.class_id).where(
            ClassInfo.teacher_id == teacher_id
        )
    )
    class_student_count = student_result.scalar() or 0

    # Fallback: also count from timetable
    tt_result = await session.execute(
        select(func.count(func.distinct(TimeTable.student_id))).select_from(
            TimeTable
        ).join(Course, TimeTable.course_id == Course.course_id).where(
            Course.teacher_id == teacher_id
        )
    )
    tt_student_count = tt_result.scalar() or 0
    student_count = max(class_student_count, tt_student_count)

    # Lesson plan count
    plan_result = await session.execute(
        select(func.count()).select_from(LessonPlan).where(
            LessonPlan.teacher_id == teacher_id
        )
    )
    plan_count = plan_result.scalar() or 0

    # Class count
    class_result = await session.execute(
        select(func.count()).select_from(ClassInfo).where(
            ClassInfo.teacher_id == teacher_id
        )
    )
    class_count = class_result.scalar() or 0

    return {
        "course_count": course_count,
        "student_count": student_count,
        "plan_count": plan_count,
        "class_count": class_count,
    }


async def get_recent_activities(
    teacher_id: str, limit: int = 10,
) -> list[dict[str, Any]]:
    """Get recent activities from operation_logs.

    Args:
        teacher_id: Teacher ID (matched against user_id in logs).
        limit: Max number of entries.

    Returns:
        List of activity dicts.
    """
    db = get_mongo_db()

    # Need to find the user_id for this teacher
    from src.db.mysql import async_session_factory

    async with async_session_factory() as session:
        result = await session.execute(
            select(TeacherExtended.user_id).where(
                TeacherExtended.teacher_id == teacher_id
            )
        )
        row = result.scalar_one_or_none()
        user_id = row or teacher_id

    cursor = db["operation_logs"].find(
        {"user_id": user_id},
        {"_id": 0},
    ).sort("operation_time", -1).limit(limit)
    return await cursor.to_list(length=limit)
