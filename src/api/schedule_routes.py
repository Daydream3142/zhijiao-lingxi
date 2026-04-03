"""Schedule API routes."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mysql import ClassSchedule, get_async_session
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import schedule_service

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleCreate(BaseModel):
    """POST /schedules request body."""

    course_id: str
    weekday: int = Field(..., ge=1, le=7, description="1=周一, 7=周日")
    start_time: str = Field(..., description="HH:MM format")
    end_time: str = Field(..., description="HH:MM format")
    location: str = Field(default="", max_length=64)
    semester: str = Field(default="2025-Spring")
    week_start: int = Field(default=1, ge=1)
    week_end: int = Field(default=16, ge=1)


class ScheduleUpdate(BaseModel):
    """PUT /schedules/{id} request body."""

    weekday: int | None = Field(default=None, ge=1, le=7)
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None
    week_start: int | None = None
    week_end: int | None = None


@router.get("", response_model=BaseResponse, summary="获取课表")
async def get_schedules(
    date_str: str | None = None,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get class schedules for the current teacher."""
    teacher_id = current_user.teacher_id or ""
    target_date = None
    if date_str:
        try:
            target_date = date.fromisoformat(date_str)
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式错误，应为 YYYY-MM-DD")
    schedules = await schedule_service.get_teacher_schedules(teacher_id, target_date)
    return BaseResponse(data=schedules)


@router.post("", response_model=BaseResponse, summary="添加课表")
async def create_schedule(
    data: ScheduleCreate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Add a schedule entry."""
    teacher_id = current_user.teacher_id or ""
    from datetime import time

    schedule_id = uuid.uuid4().hex[:16]
    start = time.fromisoformat(data.start_time)
    end = time.fromisoformat(data.end_time)

    sched = ClassSchedule(
        schedule_id=schedule_id,
        course_id=data.course_id,
        teacher_id=teacher_id,
        weekday=data.weekday,
        start_time=start,
        end_time=end,
        location=data.location,
        semester=data.semester,
        week_start=data.week_start,
        week_end=data.week_end,
    )
    session.add(sched)
    await session.commit()
    return BaseResponse(data={"schedule_id": schedule_id, "message": "课表已添加"})


@router.put("/{schedule_id}", response_model=BaseResponse, summary="修改课表")
async def update_schedule(
    schedule_id: str,
    data: ScheduleUpdate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Update a schedule entry."""
    teacher_id = current_user.teacher_id or ""
    result = await session.execute(
        select(ClassSchedule).where(
            ClassSchedule.schedule_id == schedule_id,
            ClassSchedule.teacher_id == teacher_id,
        )
    )
    sched = result.scalar_one_or_none()
    if sched is None:
        raise HTTPException(status_code=404, detail="资源不存在")

    from datetime import time

    if data.weekday is not None:
        sched.weekday = data.weekday
    if data.start_time is not None:
        sched.start_time = time.fromisoformat(data.start_time)
    if data.end_time is not None:
        sched.end_time = time.fromisoformat(data.end_time)
    if data.location is not None:
        sched.location = data.location
    if data.week_start is not None:
        sched.week_start = data.week_start
    if data.week_end is not None:
        sched.week_end = data.week_end

    await session.commit()
    return BaseResponse(message="课表已更新")


@router.delete("/{schedule_id}", response_model=BaseResponse, summary="删除课表")
async def delete_schedule(
    schedule_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Delete a schedule entry."""
    teacher_id = current_user.teacher_id or ""
    result = await session.execute(
        select(ClassSchedule).where(
            ClassSchedule.schedule_id == schedule_id,
            ClassSchedule.teacher_id == teacher_id,
        )
    )
    sched = result.scalar_one_or_none()
    if sched is None:
        raise HTTPException(status_code=404, detail="资源不存在")
    await session.delete(sched)
    await session.commit()
    return BaseResponse(message="课表已删除")
