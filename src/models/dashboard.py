"""Pydantic models for dashboard domain."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class DashboardStats(BaseModel):
    """Aggregated dashboard statistics."""

    teaching_plan_count: int = Field(default=0, description="教案总数")
    resource_count: int = Field(default=0, description="资源总数")
    question_count: int = Field(default=0, description="题目总数")
    student_count: int = Field(default=0, description="学生总数")
    course_count: int = Field(default=0, description="课程总数")


class RecentActivity(BaseModel):
    """A single recent activity entry."""

    activity_id: str = Field(..., description="活动 ID")
    activity_type: str = Field(..., description="活动类型: plan/resource/question/grading")
    title: str = Field(..., description="活动标题")
    description: str = Field(default="", description="活动描述")
    timestamp: datetime = Field(..., description="活动时间")
    related_id: Optional[str] = Field(default=None, description="关联对象 ID")


class QuickAction(BaseModel):
    """Available quick action for dashboard."""

    action_id: str = Field(..., description="操作 ID")
    label: str = Field(..., description="操作标签")
    icon: str = Field(default="", description="图标名称")
    route: str = Field(default="", description="跳转路由")
