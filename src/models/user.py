"""Pydantic models for user / authentication domain."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class UserType(str, Enum):
    """User roles in the system."""

    TEACHER = "teacher"
    STUDENT = "student"
    ADMIN = "admin"


# ── Auth request / response models ───────────────────────────


class UserCreate(BaseModel):
    """POST /api/v1/auth/register request body."""

    phone: str = Field(..., min_length=5, max_length=32, description="手机号 / 登录账号")
    password: str = Field(..., min_length=6, max_length=64, description="密码（明文，后端哈希）")
    user_type: UserType = Field(..., description="用户类型")
    name: str = Field(..., min_length=1, max_length=32, description="姓名")


class UserLogin(BaseModel):
    """POST /api/v1/auth/login request body."""

    phone: str = Field(..., min_length=5, max_length=32, description="手机号 / 登录账号")
    password: str = Field(..., min_length=6, max_length=64, description="密码")


class TokenResponse(BaseModel):
    """Successful login / register token payload."""

    user_id: str
    token: str
    user_type: UserType


# ── Profile models ────────────────────────────────────────────


class TeacherProfile(BaseModel):
    """Teacher profile aggregated from MySQL + MongoDB.

    Used by Orchestrator / Teaching Design Agent to personalise output.
    """

    teacher_id: str
    user_id: str
    name: str
    description: str = ""
    teaching_style: str = Field(default="", description="教学风格（讲授式/探究式/讨论式）")
    experience_years: int = 0
    expertise_areas: list[str] = Field(default_factory=list, description="擅长领域")
    preferences: dict = Field(default_factory=dict, description="个性化偏好（从 MongoDB 画像加载）")


class UserInfo(BaseModel):
    """Public-facing user information returned by GET /profile."""

    user_id: str
    name: str
    user_type: UserType
    is_active: bool = True
    created_at: Optional[datetime] = None

    # Teacher-specific fields (None for students)
    teacher_id: Optional[str] = None
    teaching_style: Optional[str] = None
    experience_years: Optional[int] = None
    expertise_areas: list[str] = Field(default_factory=list)


class UserPreferences(BaseModel):
    """User UI and teaching preferences stored in MongoDB."""

    dark_mode: bool = Field(default=False, description="深色模式")
    default_course_id: Optional[str] = Field(default=None, description="默认课程 ID")
    sidebar_collapsed: bool = Field(default=False, description="侧边栏折叠")
    teaching_style: str = Field(default="", description="偏好教学风格")
    notification_enabled: bool = Field(default=True, description="通知开关")


class ProfileUpdate(BaseModel):
    """PATCH /users/me/profile request body."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=32, description="姓名")
    description: Optional[str] = Field(default=None, max_length=255, description="个人简介")
    teaching_style: Optional[str] = Field(default=None, max_length=64, description="教学风格")
    experience_years: Optional[int] = Field(default=None, ge=0, description="教龄")
    expertise_areas: Optional[list[str]] = Field(default=None, description="擅长领域")


class PasswordChange(BaseModel):
    """PATCH /users/me/password request body."""

    old_password: str = Field(..., min_length=6, max_length=64, description="旧密码")
    new_password: str = Field(..., min_length=6, max_length=64, description="新密码")
