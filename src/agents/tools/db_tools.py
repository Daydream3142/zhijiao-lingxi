"""Database query tools used by Agents."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mysql import Course, LessonPlan, Subject, TeacherExtended, async_session_factory
from src.db.redis_client import redis_delete, redis_get_json, redis_set_json
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Redis TTLs ────────────────────────────────────────────────

_DRAFT_TTL = 259200      # 72 hours
_SYLLABUS_CACHE_TTL = 86400  # 24 hours (syllabus rarely changes)
_TEACHER_DB_CACHE_TTL = 7200  # 2 hours


# ── Course / Syllabus ─────────────────────────────────────────


async def get_course_syllabus(course_id: str) -> dict[str, Any] | None:
    """Fetch course + subject info from MySQL for prompt injection.

    Uses Redis cache to avoid repeated MySQL queries for the same course.
    Returns a dict with course_name, subject_name, credit, period, etc.
    """
    cache_key = f"cache:syllabus:{course_id}"
    cached = await redis_get_json(cache_key)
    if cached is not None:
        logger.debug("Redis cache HIT for syllabus %s", course_id)
        return cached

    logger.debug("Redis cache MISS for syllabus %s, loading from MySQL", course_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(Course, Subject)
            .join(Subject, Course.subject_id == Subject.subject_id)
            .where(Course.course_id == course_id)
        )
        row = result.first()
        if row is None:
            return None

        course, subject = row
        data = {
            "course_id": course.course_id,
            "course_name": course.course_name,
            "subject_name": subject.subject_name,
            "credit": subject.credit,
            "period": subject.period,
            "semester": course.semester,
            "course_info": course.course_info or "",
        }

    await redis_set_json(cache_key, data, ttl=_SYLLABUS_CACHE_TTL)
    return data


# ── Teacher Profile (MySQL side) ─────────────────────────────


async def get_teacher_profile_db(teacher_id: str) -> dict[str, Any] | None:
    """Fetch teacher extended info from MySQL.

    Uses Redis cache to avoid repeated MySQL queries.
    This is the relational data side; MongoDB profile data is loaded by
    memory_service.load_teacher_profile().
    """
    cache_key = f"cache:teacher_db:{teacher_id}"
    cached = await redis_get_json(cache_key)
    if cached is not None:
        logger.debug("Redis cache HIT for teacher_db %s", teacher_id)
        return cached

    logger.debug("Redis cache MISS for teacher_db %s, loading from MySQL", teacher_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(TeacherExtended).where(TeacherExtended.teacher_id == teacher_id)
        )
        teacher = result.scalar_one_or_none()
        if teacher is None:
            return None

        expertise: list[str] = []
        if teacher.expertise_areas:
            try:
                expertise = json.loads(teacher.expertise_areas)
            except (json.JSONDecodeError, TypeError):
                expertise = []

        data = {
            "teacher_id": teacher.teacher_id,
            "teacher_name": teacher.teacher_name,
            "description": teacher.description or "",
            "teaching_style": teacher.teaching_style or "",
            "experience_years": teacher.experience_years or 0,
            "expertise_areas": expertise,
        }

    await redis_set_json(cache_key, data, ttl=_TEACHER_DB_CACHE_TTL)
    return data


# ── Plan Draft (Redis) ───────────────────────────────────────


async def save_plan_draft(plan_id: str, plan_data: dict[str, Any]) -> str:
    """Save a lesson plan draft to Redis. Returns the plan_id."""
    key = f"draft:{plan_id}"
    await redis_set_json(key, plan_data, ttl=_DRAFT_TTL)
    logger.info("Saved plan draft: %s", plan_id)
    return plan_id


async def load_plan_draft(plan_id: str) -> dict[str, Any] | None:
    """Load a lesson plan draft from Redis."""
    return await redis_get_json(f"draft:{plan_id}")


async def delete_plan_draft(plan_id: str) -> None:
    """Delete a draft from Redis (after committing)."""
    await redis_delete(f"draft:{plan_id}")


# ── Commit Plan (MySQL) ──────────────────────────────────────


async def commit_plan(
    plan_id: str,
    course_id: str,
    teacher_id: str,
    plan_json: str,
    *,
    version: int = 1,
    outline_id: str = "",
    lecture_title: str = "",
) -> str:
    """Persist a lesson plan to MySQL. Returns the plan_id."""
    try:
        async with async_session_factory() as session:
            async with session.begin():
                # Check if plan exists (update) or is new (insert)
                result = await session.execute(
                    select(LessonPlan).where(LessonPlan.plan_id == plan_id)
                )
                existing = result.scalar_one_or_none()
                if existing:
                    existing.content = plan_json
                    existing.version = version
                    if outline_id:
                        existing.outline_id = outline_id
                    if lecture_title:
                        existing.lecture_title = lecture_title
                else:
                    session.add(
                        LessonPlan(
                            plan_id=plan_id,
                            course_id=course_id,
                            teacher_id=teacher_id,
                            content=plan_json,
                            version=version,
                            outline_id=outline_id or None,
                            lecture_title=lecture_title or None,
                        )
                    )
    except Exception:
        logger.error(
            "commit_plan failed for plan_id=%s course=%s teacher=%s",
            plan_id, course_id, teacher_id, exc_info=True,
        )
        raise
    logger.info("Committed plan %s (v%d) to MySQL", plan_id, version)
    return plan_id
