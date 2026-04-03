"""Scheduler service: periodic tasks using APScheduler."""

from __future__ import annotations

from datetime import date

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from src.utils.logger import get_logger

logger = get_logger(__name__)

scheduler = AsyncIOScheduler()


async def check_upcoming_classes() -> None:
    """Daily 7:00 — check today's classes for all teachers and create notifications."""
    try:
        from sqlalchemy import select

        from src.db.mysql import ClassSchedule, TeacherExtended, async_session_factory
        from src.services.notification_service import create_notification

        today = date.today()
        weekday = today.isoweekday()

        async with async_session_factory() as session:
            result = await session.execute(
                select(ClassSchedule).where(ClassSchedule.weekday == weekday)
            )
            schedules = result.scalars().all()

        for sched in schedules:
            await create_notification(
                teacher_id=sched.teacher_id,
                type_="schedule",
                title="今日课程提醒",
                message=f"今天 {sched.start_time} 在 {sched.location} 有课",
                related_id=sched.course_id,
                related_type="course",
            )
        logger.info("Checked upcoming classes: %d schedules today", len(schedules))
    except Exception:
        logger.exception("check_upcoming_classes failed")


async def check_tomorrow_exams() -> None:
    """Daily 20:00 — check for exams scheduled tomorrow (placeholder).

    Since exams are stored in MongoDB without strict date scheduling,
    this is a placeholder for future exam-date tracking.
    """
    logger.info("check_tomorrow_exams: placeholder executed")


def start_scheduler() -> None:
    """Register jobs and start the scheduler."""
    scheduler.add_job(
        check_upcoming_classes,
        "cron",
        hour=7,
        minute=0,
        id="check_upcoming_classes",
        replace_existing=True,
    )
    scheduler.add_job(
        check_tomorrow_exams,
        "cron",
        hour=20,
        minute=0,
        id="check_tomorrow_exams",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("APScheduler started with %d jobs", len(scheduler.get_jobs()))


def stop_scheduler() -> None:
    """Shut down the scheduler."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped")
