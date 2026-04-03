"""Teaching Outline API routes: CRUD for lecture-based syllabus."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.api.dependencies import get_current_user
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/outlines", tags=["outlines"])


class OutlineCreateRequest(BaseModel):
    """POST /outlines request body."""

    course_id: str
    lecture_number: int = Field(ge=1)
    title: str
    description: str = ""
    topics_text: str = ""
    class_hours: int = Field(default=2, ge=1)
    sort_order: int = 0


class OutlineUpdateRequest(BaseModel):
    """PUT /outlines/{outline_id} request body."""

    lecture_number: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    topics_text: Optional[str] = None
    class_hours: Optional[int] = None
    sort_order: Optional[int] = None


class ReorderRequest(BaseModel):
    """PATCH /outlines/reorder request body."""

    course_id: str
    order: list[dict[str, Any]] = Field(
        ..., description="List of {outline_id, sort_order}",
    )


# ── GET /outlines ────────────────────────────────────────────


@router.get("", response_model=BaseResponse, summary="获取大纲列表")
async def list_outlines(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """List teaching outlines for a course."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    outlines = await outline_service.get_outlines(course_id, teacher_id)
    return BaseResponse(data=outlines)


# ── POST /outlines ───────────────────────────────────────────


@router.post("", response_model=BaseResponse, summary="创建大纲讲次")
async def create_outline(
    req: OutlineCreateRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Create a new teaching outline entry with auto topic matching."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    outline = await outline_service.create_outline(
        req.course_id, teacher_id, req.model_dump(),
    )
    return BaseResponse(data=outline)


# ── PUT /outlines/{outline_id} ───────────────────────────────


@router.put("/{outline_id}", response_model=BaseResponse, summary="更新大纲讲次")
async def update_outline(
    outline_id: str,
    req: OutlineUpdateRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Update a teaching outline entry."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(400, "No fields to update")

    result = await outline_service.update_outline(outline_id, teacher_id, updates)
    if result is None:
        raise HTTPException(404, "大纲讲次不存在或无权修改")
    return BaseResponse(data=result)


# ── DELETE /outlines/{outline_id} ────────────────────────────


@router.delete("/{outline_id}", response_model=BaseResponse, summary="删除大纲讲次")
async def delete_outline(
    outline_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete a teaching outline entry."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    await outline_service.delete_outline(outline_id, teacher_id)
    return BaseResponse(message="大纲讲次已删除")


# ── PATCH /outlines/reorder ──────────────────────────────────


@router.patch("/reorder", response_model=BaseResponse, summary="批量排序大纲")
async def reorder_outlines(
    req: ReorderRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Batch reorder teaching outlines."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    await outline_service.reorder_outlines(req.course_id, teacher_id, req.order)
    return BaseResponse(message="排序已更新")


# ── POST /outlines/{outline_id}/rematch ──────────────────────


@router.post("/{outline_id}/rematch", response_model=BaseResponse, summary="重新匹配知识点")
async def rematch_outline(
    outline_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Re-run topic matching for a single outline."""
    from src.services import outline_service

    teacher_id = current_user.teacher_id or ""
    matched_ids = await outline_service.rematch_outline(outline_id, teacher_id)
    return BaseResponse(data={"matched_topic_ids": matched_ids})
