"""Central API router registration."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from src.api.agent_routes import router as agent_router
from src.api.analytics_routes import router as analytics_router
from src.api.auth_routes import router as auth_router
from src.api.class_routes import router as class_router
from src.api.course_routes import router as course_router
from src.api.dashboard_routes import router as dashboard_router
from src.api.exam_routes import router as exam_router
from src.api.grading_routes import router as grading_router
from src.api.health import router as health_router
from src.api.import_routes import router as import_router
from src.api.knowledge_graph_routes import router as kg_router
from src.api.memo_routes import router as memo_router
from src.api.notification_routes import router as notification_router
from src.api.orchestrate_routes import router as orchestrate_router
from src.api.outline_routes import router as outline_router
from src.api.question_routes import router as question_router
from src.api.resource_routes import router as resource_router
from src.api.schedule_routes import router as schedule_router
from src.api.student_routes import router as student_router
from src.api.teaching_design_routes import router as teaching_design_router
from src.api.user_routes import router as user_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(agent_router)
api_router.include_router(auth_router)
api_router.include_router(class_router)
api_router.include_router(course_router)
api_router.include_router(dashboard_router)
api_router.include_router(exam_router)
api_router.include_router(analytics_router)
api_router.include_router(grading_router)
api_router.include_router(import_router)
api_router.include_router(kg_router)
api_router.include_router(memo_router)
api_router.include_router(notification_router)
api_router.include_router(orchestrate_router)
api_router.include_router(outline_router)
api_router.include_router(question_router)
api_router.include_router(resource_router)
api_router.include_router(schedule_router)
api_router.include_router(student_router)
api_router.include_router(teaching_design_router)
api_router.include_router(user_router)


def register_routers(app: Any) -> None:
    """Mount all routers onto the FastAPI application."""
    # Health check (no prefix)
    app.include_router(health_router)
    # Versioned API routes
    app.include_router(api_router)
