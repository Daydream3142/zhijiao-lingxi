"""Dashboard service: aggregate statistics from MySQL and MongoDB."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mongodb import get_mongo_db
from src.db.mysql import Course, LessonPlan, StudentAnswer, User, async_session_factory
from src.db.redis_client import get_redis, redis_delete, redis_get_json, redis_set_json
from src.models.dashboard import DashboardStats, QuickAction, RecentActivity
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def get_dashboard_stats(session: AsyncSession, teacher_id: str) -> DashboardStats:
    """Aggregate counts for the teacher's dashboard.

    Args:
        session: SQLAlchemy async session.
        teacher_id: Current teacher's ID.

    Returns:
        DashboardStats with counts.
    """
    # Teaching plan count
    plan_result = await session.execute(
        select(func.count()).select_from(LessonPlan).where(
            LessonPlan.teacher_id == teacher_id
        )
    )
    plan_count = plan_result.scalar() or 0

    # Course count
    course_result = await session.execute(
        select(func.count()).select_from(Course).where(
            Course.teacher_id == teacher_id
        )
    )
    course_count = course_result.scalar() or 0

    # Student count (enrolled in teacher's courses)
    from src.db.mysql import TimeTable
    student_result = await session.execute(
        select(func.count(func.distinct(TimeTable.student_id))).select_from(
            TimeTable
        ).join(Course, TimeTable.course_id == Course.course_id).where(
            Course.teacher_id == teacher_id
        )
    )
    student_count = student_result.scalar() or 0

    # Resource count from MongoDB
    db = get_mongo_db()
    resource_count = await db["resource_contents"].count_documents({})

    # Question count from MongoDB (exams for this teacher)
    question_count = await db["exams"].count_documents({"teacher_id": teacher_id})

    return DashboardStats(
        teaching_plan_count=plan_count,
        resource_count=resource_count,
        question_count=question_count,
        student_count=student_count,
        course_count=course_count,
    )


async def get_recent_activities(teacher_id: str, limit: int = 10) -> list[RecentActivity]:
    """Get recent activities across all modules.

    Args:
        teacher_id: Current teacher's ID.
        limit: Max number of activities to return.

    Returns:
        List of RecentActivity sorted by timestamp descending.
    """
    db = get_mongo_db()
    activities: list[RecentActivity] = []

    # Recent teaching plans from MongoDB
    plans = await db["teaching_plans"].find(
        {"teacher_id": teacher_id},
        {"_id": 0, "plan_id": 1, "title": 1, "created_at": 1},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)

    for p in plans:
        activities.append(RecentActivity(
            activity_id=p.get("plan_id", ""),
            activity_type="plan",
            title=p.get("title", "教学设计"),
            description="生成教学设计方案",
            timestamp=p.get("created_at", datetime.now()),
            related_id=p.get("plan_id"),
        ))

    # Recent exams
    qsets = await db["exams"].find(
        {"teacher_id": teacher_id},
        {"_id": 0, "exam_id": 1, "title": 1, "created_at": 1},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)

    for q in qsets:
        activities.append(RecentActivity(
            activity_id=q.get("exam_id", ""),
            activity_type="question",
            title=q.get("title", "智能出题"),
            description="生成题目集",
            timestamp=q.get("created_at", datetime.now()),
            related_id=q.get("exam_id"),
        ))

    # Sort all by timestamp descending and limit
    activities.sort(key=lambda a: a.timestamp, reverse=True)
    return activities[:limit]


def get_quick_actions() -> list[QuickAction]:
    """Return available quick actions for the dashboard.

    Returns:
        Static list of QuickAction items.
    """
    return [
        QuickAction(
            action_id="create_plan",
            label="创建教案",
            icon="FileText",
            route="/teaching-design",
        ),
        QuickAction(
            action_id="generate_quiz",
            label="智能出题",
            icon="PenTool",
            route="/exam",
        ),
        QuickAction(
            action_id="find_resource",
            label="查找资源",
            icon="Search",
            route="/resources",
        ),
        QuickAction(
            action_id="view_analytics",
            label="学情分析",
            icon="BarChart3",
            route="/analytics",
        ),
    ]


async def get_dashboard_tasks(teacher_id: str) -> list[dict[str, Any]]:
    """Aggregate tasks: memos + upcoming classes + ungraded answers + draft plans.

    Args:
        teacher_id: Teacher ID.

    Returns:
        List of task dicts.
    """
    tasks: list[dict[str, Any]] = []

    # Memos (active)
    db = get_mongo_db()
    memos = await db["teacher_memos"].find(
        {"teacher_id": teacher_id, "status": "active"},
        {"_id": 0, "memo_id": 1, "title": 1, "due_date": 1, "priority": 1},
    ).sort("due_date", 1).limit(5).to_list(length=5)
    for m in memos:
        tasks.append({
            "type": "memo",
            "id": m.get("memo_id"),
            "title": m.get("title", "备忘"),
            "priority": m.get("priority", "medium"),
            "due_date": m.get("due_date"),
        })

    # Upcoming classes (next 24h)
    from src.services.schedule_service import get_upcoming_classes
    try:
        upcoming = await get_upcoming_classes(teacher_id, hours=24)
        for cls in upcoming[:3]:
            tasks.append({
                "type": "class",
                "id": cls.get("schedule_id"),
                "title": f"{cls.get('course_name', '课程')} - {cls.get('location', '')}",
                "priority": "high",
                "due_date": cls.get("date"),
            })
    except Exception:
        logger.debug("Failed to load upcoming classes for dashboard")

    # Ungraded answers count
    async with async_session_factory() as session:
        from src.db.mysql import Course as C
        # Get courses for this teacher
        course_result = await session.execute(
            select(C.course_id).where(C.teacher_id == teacher_id)
        )
        course_ids = [r[0] for r in course_result.all()]

    if course_ids:
        # Get exam_ids belonging to this teacher
        teacher_exams = await db["exams"].find(
            {"teacher_id": teacher_id}, {"_id": 0, "exam_id": 1},
        ).to_list(length=100)
        exam_ids = [e["exam_id"] for e in teacher_exams if "exam_id" in e]

        # Check actual ungraded answers for this teacher's exams
        actual_ungraded = 0
        if exam_ids:
            async with async_session_factory() as session:
                ungraded_result = await session.execute(
                    select(func.count()).select_from(StudentAnswer).where(
                        StudentAnswer.status == "pending",
                        StudentAnswer.exam_set_id.in_(exam_ids),
                    )
                )
                actual_ungraded = ungraded_result.scalar() or 0
        if actual_ungraded > 0:
            tasks.append({
                "type": "grading",
                "id": "ungraded",
                "title": f"{actual_ungraded} 份答卷待批改",
                "priority": "medium",
            })

    # Draft plans
    async with async_session_factory() as session:
        draft_result = await session.execute(
            select(func.count()).select_from(LessonPlan).where(
                LessonPlan.teacher_id == teacher_id,
                LessonPlan.status == "draft",
            )
        )
        draft_count = draft_result.scalar() or 0
    if draft_count > 0:
        tasks.append({
            "type": "plan",
            "id": "drafts",
            "title": f"{draft_count} 份教案草稿待完善",
            "priority": "low",
        })

    return tasks


async def get_dashboard_recommendations(teacher_id: str) -> list[dict[str, Any]]:
    """Get resource recommendations for dashboard.

    Uses Redis cache `recommend:{teacher_id}`, falls back to ChromaDB.

    Args:
        teacher_id: Teacher ID.

    Returns:
        List of recommendation dicts.
    """
    cache_key = f"recommend:{teacher_id}"
    cached = await redis_get_json(cache_key)
    if cached:
        return cached  # type: ignore[return-value]

    # Fallback: get recent teaching plans and find related resources
    db = get_mongo_db()
    plans = await db["teaching_plans"].find(
        {"teacher_id": teacher_id},
        {"_id": 0, "title": 1, "topic": 1, "knowledge_points": 1},
    ).sort("created_at", -1).limit(3).to_list(length=3)

    recommendations: list[dict[str, Any]] = []

    # Get resources from MongoDB
    resources = await db["resource_contents"].find(
        {}, {"_id": 0, "resource_id": 1, "metadata": 1}
    ).limit(5).to_list(length=5)

    for r in resources:
        meta = r.get("metadata", {})
        recommendations.append({
            "resource_id": r.get("resource_id", ""),
            "title": meta.get("title", ""),
            "description": meta.get("description", ""),
            "resource_type": meta.get("resource_type", "document"),
            "reason": "系统推荐的教学资源",
        })

    if recommendations:
        await redis_set_json(cache_key, recommendations, ttl=600)

    return recommendations


async def get_efficiency_stats(teacher_id: str) -> dict[str, Any]:
    """Get teaching efficiency statistics.

    Args:
        teacher_id: Teacher ID.

    Returns:
        Dict with completion rates, online time, ungraded count.
    """
    cache_key = f"dashboard:efficiency:{teacher_id}"
    cached = await redis_get_json(cache_key)
    if cached:
        return cached

    async with async_session_factory() as session:
        # Plan completion rate
        total_plans = await session.execute(
            select(func.count()).select_from(LessonPlan).where(
                LessonPlan.teacher_id == teacher_id
            )
        )
        total_plan_count = total_plans.scalar() or 0

        published_plans = await session.execute(
            select(func.count()).select_from(LessonPlan).where(
                LessonPlan.teacher_id == teacher_id,
                LessonPlan.status == "published",
            )
        )
        published_count = published_plans.scalar() or 0

        # Ungraded answers (only for this teacher's exams)
        db = get_mongo_db()
        teacher_exams = await db["exams"].find(
            {"teacher_id": teacher_id}, {"_id": 0, "exam_id": 1},
        ).to_list(length=100)
        exam_ids = [e["exam_id"] for e in teacher_exams if "exam_id" in e]

        if exam_ids:
            ungraded_result = await session.execute(
                select(func.count()).select_from(StudentAnswer).where(
                    StudentAnswer.status == "pending",
                    StudentAnswer.exam_set_id.in_(exam_ids),
                )
            )
            ungraded_count = ungraded_result.scalar() or 0
        else:
            ungraded_count = 0

    # Online minutes from Redis
    redis = get_redis()
    today_key = f"online:{teacher_id}:{date.today().isoformat()}"
    online_minutes = await redis.scard(today_key)

    stats = {
        "total_plans": total_plan_count,
        "published_plans": published_count,
        "completion_rate": round(published_count / max(total_plan_count, 1), 2),
        "ungraded_count": ungraded_count,
        "online_minutes_today": online_minutes,
    }

    await redis_set_json(cache_key, stats, ttl=600)
    return stats


async def invalidate_recommendations(teacher_id: str) -> None:
    """Delete recommendations cache, triggering a refresh on next request.

    Args:
        teacher_id: Teacher ID.
    """
    await redis_delete(f"recommend:{teacher_id}")


async def record_heartbeat(teacher_id: str) -> None:
    """Record a heartbeat for online time tracking.

    Args:
        teacher_id: Teacher ID.
    """
    redis = get_redis()
    today = date.today().isoformat()
    key = f"online:{teacher_id}:{today}"
    minute = datetime.now(timezone.utc).strftime("%H:%M")
    await redis.sadd(key, minute)
    await redis.expire(key, 172800)  # 48h TTL
