"""User profile and preferences API routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mongodb import get_mongo_db
from src.db.mysql import TeacherExtended, get_async_session
from src.models.response import BaseResponse
from src.models.user import PasswordChange, ProfileUpdate, UserInfo, UserPreferences
from src.services.auth_service import _hash_password, _verify_password
from src.utils.exceptions import AuthenticationError, NotFoundError

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me/profile", response_model=BaseResponse, summary="获取用户完整资料")
async def get_profile(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get full user profile (extends /auth/profile)."""
    return BaseResponse(data=current_user.model_dump())


@router.patch("/me/profile", response_model=BaseResponse, summary="更新用户资料")
async def update_profile(
    data: ProfileUpdate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Update display name, description, teaching style, etc."""
    if not current_user.teacher_id:
        raise NotFoundError("仅教师用户可更新资料")

    result = await session.execute(
        select(TeacherExtended).where(
            TeacherExtended.teacher_id == current_user.teacher_id
        )
    )
    teacher = result.scalar_one_or_none()
    if teacher is None:
        raise NotFoundError("教师信息不存在")

    if data.name is not None:
        teacher.teacher_name = data.name
    if data.description is not None:
        teacher.description = data.description
    if data.teaching_style is not None:
        teacher.teaching_style = data.teaching_style
    if data.experience_years is not None:
        teacher.experience_years = data.experience_years
    if data.expertise_areas is not None:
        teacher.expertise_areas = json.dumps(data.expertise_areas, ensure_ascii=False)

    await session.commit()

    return BaseResponse(message="资料更新成功", data={"updated_fields": [
        k for k, v in data.model_dump(exclude_none=True).items()
    ]})


@router.patch("/me/password", response_model=BaseResponse, summary="修改密码")
async def change_password(
    data: PasswordChange,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Change the current user's password."""
    from src.db.mysql import User

    result = await session.execute(
        select(User).where(User.user_id == current_user.user_id)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise NotFoundError("用户不存在")

    if not _verify_password(data.old_password, user.user_password):
        raise AuthenticationError("旧密码错误")

    user.user_password = _hash_password(data.new_password)
    await session.commit()

    return BaseResponse(message="密码修改成功")


@router.get("/me/preferences", response_model=BaseResponse, summary="获取用户偏好设置")
async def get_preferences(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get UI and teaching preferences from MongoDB."""
    db = get_mongo_db()
    prefs = await db["user_preferences"].find_one(
        {"user_id": current_user.user_id},
        {"_id": 0},
    )
    if prefs is None:
        prefs = UserPreferences().model_dump()
        prefs["user_id"] = current_user.user_id
    return BaseResponse(data=prefs)


@router.get("/me/teaching-stats", response_model=BaseResponse, summary="获取教学统计")
async def get_teaching_stats(
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get aggregated teaching statistics for the current teacher."""
    from src.services import user_service

    teacher_id = current_user.teacher_id or ""
    stats = await user_service.get_teaching_stats(session, teacher_id)
    return BaseResponse(data=stats)


@router.get("/me/recent-activities", response_model=BaseResponse, summary="获取最近活动")
async def get_recent_activities_user(
    limit: int = 10,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get recent activities from operation logs."""
    from src.services import user_service

    teacher_id = current_user.teacher_id or ""
    activities = await user_service.get_recent_activities(teacher_id, limit)
    return BaseResponse(data=activities)


@router.put("/me/preferences", response_model=BaseResponse, summary="保存用户偏好设置")
async def save_preferences(
    prefs: UserPreferences,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Save UI and teaching preferences to MongoDB."""
    db = get_mongo_db()
    doc = prefs.model_dump()
    doc["user_id"] = current_user.user_id
    await db["user_preferences"].update_one(
        {"user_id": current_user.user_id},
        {"$set": doc},
        upsert=True,
    )
    return BaseResponse(message="偏好设置已保存", data=doc)
