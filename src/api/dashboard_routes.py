"""Dashboard API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mysql import get_async_session
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats", response_model=BaseResponse, summary="获取仪表盘统计数据")
async def get_stats(
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Return aggregated stats for the teacher's dashboard."""
    teacher_id = current_user.teacher_id or ""
    stats = await dashboard_service.get_dashboard_stats(session, teacher_id)
    return BaseResponse(data=stats.model_dump())


@router.get("/recent-activities", response_model=BaseResponse, summary="获取最近活动")
async def get_recent_activities(
    limit: int = 10,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return recent activities across all modules."""
    teacher_id = current_user.teacher_id or ""
    activities = await dashboard_service.get_recent_activities(teacher_id, limit)
    return BaseResponse(data=[a.model_dump() for a in activities])


@router.get("/quick-actions", response_model=BaseResponse, summary="获取快捷操作列表")
async def get_quick_actions(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return available quick actions."""
    actions = dashboard_service.get_quick_actions()
    return BaseResponse(data=[a.model_dump() for a in actions])


@router.get("/tasks", response_model=BaseResponse, summary="获取任务提醒")
async def get_tasks(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return aggregated task reminders (memos, classes, ungraded, drafts)."""
    teacher_id = current_user.teacher_id or ""
    tasks = await dashboard_service.get_dashboard_tasks(teacher_id)
    return BaseResponse(data=tasks)


@router.get("/recommendations", response_model=BaseResponse, summary="获取推荐资源")
async def get_recommendations(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return recommended resources for the dashboard."""
    teacher_id = current_user.teacher_id or ""
    recs = await dashboard_service.get_dashboard_recommendations(teacher_id)
    return BaseResponse(data=recs)


@router.get("/efficiency", response_model=BaseResponse, summary="获取备课效率")
async def get_efficiency(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return teaching efficiency statistics."""
    teacher_id = current_user.teacher_id or ""
    stats = await dashboard_service.get_efficiency_stats(teacher_id)
    return BaseResponse(data=stats)


@router.post("/heartbeat", response_model=BaseResponse, summary="心跳上报")
async def heartbeat(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Record a heartbeat for online time tracking."""
    teacher_id = current_user.teacher_id or ""
    await dashboard_service.record_heartbeat(teacher_id)
    return BaseResponse(message="ok")
