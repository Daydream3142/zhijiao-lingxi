"""Memo (reminder) API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.api.dependencies import get_current_user
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import memo_service

router = APIRouter(prefix="/memos", tags=["memos"])


class MemoCreate(BaseModel):
    """POST /memos request body."""

    title: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)
    due_date: str | None = None
    priority: str = Field(default="medium", pattern="^(low|medium|high)$")
    related_course_id: str | None = None


class MemoUpdate(BaseModel):
    """PATCH /memos/{id} request body."""

    title: str | None = None
    description: str | None = None
    due_date: str | None = None
    priority: str | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    status: str | None = None


@router.get("", response_model=BaseResponse, summary="获取备忘列表")
async def list_memos(
    status: str | None = None,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get all memos for the current teacher."""
    teacher_id = current_user.teacher_id or ""
    memos = await memo_service.get_memos(teacher_id, status=status)
    return BaseResponse(data=memos)


@router.post("", response_model=BaseResponse, summary="创建备忘")
async def create_memo(
    data: MemoCreate,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Create a new memo."""
    teacher_id = current_user.teacher_id or ""
    memo_id = await memo_service.create_memo(teacher_id, data.model_dump())
    return BaseResponse(data={"memo_id": memo_id, "message": "备忘已创建"})


@router.patch("/{memo_id}", response_model=BaseResponse, summary="更新备忘")
async def update_memo(
    memo_id: str,
    data: MemoUpdate,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Update an existing memo."""
    updates = data.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="无更新字段")
    teacher_id = current_user.teacher_id or ""
    ok = await memo_service.update_memo(memo_id, updates, teacher_id)
    if not ok:
        raise HTTPException(status_code=404, detail="资源不存在")
    return BaseResponse(message="备忘已更新")


@router.delete("/{memo_id}", response_model=BaseResponse, summary="删除备忘")
async def delete_memo(
    memo_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete a memo."""
    teacher_id = current_user.teacher_id or ""
    ok = await memo_service.delete_memo(memo_id, teacher_id)
    if not ok:
        raise HTTPException(status_code=404, detail="资源不存在")
    return BaseResponse(message="备忘已删除")
