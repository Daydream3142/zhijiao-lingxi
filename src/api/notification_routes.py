"""Notification API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.api.dependencies import get_current_user
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import notification_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=BaseResponse, summary="获取通知列表")
async def list_notifications(
    limit: int = 10,
    unread_only: bool = False,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get notifications for the current teacher."""
    teacher_id = current_user.teacher_id or ""
    notifications = await notification_service.get_notifications(
        teacher_id, limit=limit, unread_only=unread_only,
    )
    return BaseResponse(data=notifications)


@router.patch("/{notification_id}/read", response_model=BaseResponse, summary="标记已读")
async def mark_read(
    notification_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Mark a single notification as read."""
    teacher_id = current_user.teacher_id or ""
    await notification_service.mark_as_read(notification_id, teacher_id)
    return BaseResponse(message="已标记为已读")


@router.post("/read-all", response_model=BaseResponse, summary="全部已读")
async def mark_all_read(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Mark all notifications as read."""
    teacher_id = current_user.teacher_id or ""
    count = await notification_service.mark_all_as_read(teacher_id)
    return BaseResponse(data={"updated_count": count})


@router.get("/unread-count", response_model=BaseResponse, summary="未读数量")
async def unread_count(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get unread notification count."""
    teacher_id = current_user.teacher_id or ""
    count = await notification_service.get_unread_count(teacher_id)
    return BaseResponse(data={"unread_count": count})
