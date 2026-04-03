"""Class management API routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mysql import ClassInfo, ClassStudent, get_async_session
from src.models.response import BaseResponse
from src.models.user import UserInfo

router = APIRouter(prefix="/classes", tags=["classes"])


class ClassCreate(BaseModel):
    """POST /classes request body."""

    class_name: str = Field(..., min_length=1, max_length=64)
    semester: str = Field(default="2025-Spring")


@router.get("", response_model=BaseResponse, summary="获取班级列表")
async def list_classes(
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get all classes for the current teacher."""
    teacher_id = current_user.teacher_id or ""
    result = await session.execute(
        select(ClassInfo).where(ClassInfo.teacher_id == teacher_id)
    )
    classes = result.scalars().all()
    data = [
        {
            "class_id": c.class_id,
            "class_name": c.class_name,
            "student_count": c.student_count,
            "semester": c.semester,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in classes
    ]
    return BaseResponse(data=data)


@router.get("/{class_id}/students", response_model=BaseResponse, summary="获取学生名单")
async def list_students(
    class_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get students in a class."""
    result = await session.execute(
        select(ClassStudent).where(ClassStudent.class_id == class_id)
    )
    students = result.scalars().all()
    data = [
        {
            "student_id": s.student_id,
            "student_name": s.student_name,
            "student_number": s.student_number,
            "enrolled_at": s.enrolled_at.isoformat() if s.enrolled_at else None,
        }
        for s in students
    ]
    return BaseResponse(data=data)


@router.post("", response_model=BaseResponse, summary="创建班级")
async def create_class(
    data: ClassCreate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Create a new class."""
    teacher_id = current_user.teacher_id or ""
    class_id = f"CLS{uuid.uuid4().hex[:8].upper()}"
    cls = ClassInfo(
        class_id=class_id,
        class_name=data.class_name,
        teacher_id=teacher_id,
        semester=data.semester,
    )
    session.add(cls)
    await session.commit()
    return BaseResponse(data={"class_id": class_id, "message": "班级已创建"})


class ClassUpdate(BaseModel):
    """PUT /classes/{class_id} request body."""

    class_name: str | None = None
    semester: str | None = None


@router.put("/{class_id}", response_model=BaseResponse, summary="更新班级")
async def update_class(
    class_id: str,
    data: ClassUpdate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Update a class."""
    teacher_id = current_user.teacher_id or ""
    result = await session.execute(
        select(ClassInfo).where(
            ClassInfo.class_id == class_id,
            ClassInfo.teacher_id == teacher_id,
        )
    )
    cls = result.scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=404, detail="班级不存在")
    if data.class_name is not None:
        cls.class_name = data.class_name
    if data.semester is not None:
        cls.semester = data.semester
    await session.commit()
    return BaseResponse(data={"class_id": class_id, "message": "班级已更新"})


@router.delete("/{class_id}", response_model=BaseResponse, summary="删除班级")
async def delete_class(
    class_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Delete a class."""
    result = await session.execute(
        select(ClassInfo).where(ClassInfo.class_id == class_id)
    )
    cls = result.scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=404, detail="班级不存在")
    await session.delete(cls)
    await session.commit()
    return BaseResponse(message="班级已删除")
