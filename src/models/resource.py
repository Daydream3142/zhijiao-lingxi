"""Pydantic models for teaching resource domain."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class ResourceType(str, Enum):
    """Types of teaching resources."""

    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    PPT = "ppt"
    DOCUMENT = "document"


class Difficulty(str, Enum):
    """Resource difficulty levels."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class ResourceRecommendation(BaseModel):
    """A single resource recommendation returned by Resource Agent.

    Written into ``AgentState.resources`` and sent to the frontend.
    """

    resource_id: str = Field(..., description="资源业务 ID")
    title: str = Field(..., description="资源标题")
    description: str = Field(default="", description="资源描述")
    resource_type: ResourceType = Field(..., description="资源类型")
    format: str = Field(default="", description="文件格式（pdf/mp4/pptx 等）")
    difficulty: Difficulty = Field(default=Difficulty.MEDIUM, description="难度")
    chapter: str = Field(default="", description="所属章节")
    knowledge_points: list[str] = Field(default_factory=list, description="关联知识点 ID")
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0, description="相关度评分（0-1）")
    match_reason: str = Field(default="", description="推荐理由")
    source: str = Field(default="", description="资源来源")
    rating: float = Field(default=0.0, ge=0.0, le=5.0, description="用户评分（0-5）")


class ResourceMetadata(BaseModel):
    """Full resource metadata stored in MongoDB ``resource_contents``."""

    resource_id: str
    resource_type: ResourceType
    file_path: str = Field(default="", description="文件路径或 URL")
    title: str
    description: str = ""
    course_id: str = ""
    chapter: str = ""
    knowledge_points: list[str] = Field(default_factory=list)
    difficulty: Difficulty = Difficulty.MEDIUM
    format: str = ""
    source: str = ""
    upload_time: Optional[datetime] = None
    usage_count: int = 0
    rating: float = 0.0


class ResourceSearchQuery(BaseModel):
    """Query parameters for resource search endpoint."""

    q: str = Field(default="", description="搜索关键词")
    resource_type: Optional[ResourceType] = Field(default=None, description="资源类型筛选")
    course_id: Optional[str] = Field(default=None, description="课程 ID 筛选")
    chapter: Optional[str] = Field(default=None, description="章节筛选")
    difficulty: Optional[Difficulty] = Field(default=None, description="难度筛选")
    limit: int = Field(default=10, ge=1, le=50, description="返回数量上限")
    session_id: str | None = Field(default=None, description="搜索会话 ID，为空时自动创建")
    new_session: bool = Field(default=False, description="强制开新会话")


class ResourceFavorite(BaseModel):
    """A favorited resource record stored in MongoDB."""

    user_id: str = Field(..., description="用户 ID")
    resource_id: str = Field(..., description="资源 ID")
    title: str = Field(default="", description="资源标题")
    resource_type: str = Field(default="", description="资源类型")
    created_at: Optional[datetime] = None


class ResourceCategory(BaseModel):
    """Resource category/type for filtering."""

    category_id: str = Field(..., description="分类 ID")
    name: str = Field(..., description="分类名称")
    count: int = Field(default=0, description="资源数量")


class SearchSession(BaseModel):
    """AI 搜索会话，存储伪多轮上下文。"""

    session_id: str
    teacher_id: str
    course_id: str = ""
    topic_focus: str = ""
    previous_queries: list[str] = Field(default_factory=list)
    excluded_resource_ids: list[str] = Field(default_factory=list)
    recommended_history: list[dict[str, Any]] = Field(default_factory=list)
    turn_count: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_active: datetime = Field(default_factory=datetime.utcnow)
