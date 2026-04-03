"""Schedule service: class schedule queries."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mysql import ClassSchedule, Course, async_session_factory
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def get_teacher_schedules(
    teacher_id: str, target_date: Optional[date] = None,
) -> list[dict]:
    """Get class schedules for a teacher.

    Args:
        teacher_id: Teacher ID.
        target_date: If given, filter to that weekday.

    Returns:
        List of schedule dicts.
    """
    async with async_session_factory() as session:
        stmt = select(ClassSchedule, Course.course_name).join(
            Course, ClassSchedule.course_id == Course.course_id
        ).where(ClassSchedule.teacher_id == teacher_id)

        if target_date:
            weekday = target_date.isoweekday()  # 1=Mon, 7=Sun
            stmt = stmt.where(ClassSchedule.weekday == weekday)

        result = await session.execute(stmt)
        rows = result.all()

        schedules = []
        for sched, course_name in rows:
            schedules.append({
                "schedule_id": sched.schedule_id,
                "course_id": sched.course_id,
                "course_name": course_name,
                "teacher_id": sched.teacher_id,
                "weekday": sched.weekday,
                "start_time": sched.start_time.isoformat() if isinstance(sched.start_time, time) else str(sched.start_time),
                "end_time": sched.end_time.isoformat() if isinstance(sched.end_time, time) else str(sched.end_time),
                "location": sched.location,
                "semester": sched.semester,
                "week_start": sched.week_start,
                "week_end": sched.week_end,
            })
        return schedules


async def get_upcoming_classes(teacher_id: str, hours: int = 24) -> list[dict]:
    """Get classes happening within the next N hours.

    Args:
        teacher_id: Teacher ID.
        hours: Lookahead window.

    Returns:
        List of upcoming class dicts.
    """
    now = datetime.now()
    today = now.date()
    tomorrow = today + timedelta(days=1)

    schedules = []
    # Check today and tomorrow
    for d in [today, tomorrow]:
        day_schedules = await get_teacher_schedules(teacher_id, d)
        for s in day_schedules:
            start_str = s["start_time"]
            try:
                start_time = time.fromisoformat(start_str)
            except (ValueError, TypeError):
                continue
            class_dt = datetime.combine(d, start_time)
            if now <= class_dt <= now + timedelta(hours=hours):
                s["date"] = d.isoformat()
                schedules.append(s)

    return schedules
