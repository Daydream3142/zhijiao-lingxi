"""Pydantic models for course domain."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CourseCreate(BaseModel):
    """Request body for creating a course."""

    course_name: str = Field(..., description="课程名称")
    subject_id: str = Field(default="", description="科目 ID")
    class_ids: list[str] = Field(default_factory=list, description="关联班级 ID 列表")
    semester: str = Field(default="", description="学期")
    allowed_number: int = Field(default=80, description="课容量")
    course_info: str | None = Field(default=None, description="课程简介")


class CourseUpdate(BaseModel):
    """Request body for updating a course."""

    course_name: str | None = None
    course_info: str | None = None
    allowed_number: int | None = None
    class_ids: list[str] | None = None


class ChapterInfo(BaseModel):
    """Chapter information with knowledge point counts."""

    chapter_id: str = Field(..., description="章节 ID")
    chapter_name: str = Field(..., description="章节名称")
    chapter_order: int = Field(default=0, description="章节序号")
    knowledge_point_count: int = Field(default=0, description="知识点数量")


class CourseClassInfo(BaseModel):
    """Class info attached to a course."""

    class_id: str
    class_name: str
    student_count: int = 0


class CourseInfo(BaseModel):
    """Course information returned by API."""

    course_id: str = Field(..., description="课程 ID")
    course_name: str = Field(..., description="课程名称")
    subject_id: str = Field(default="", description="科目 ID")
    semester: str = Field(default="", description="学期")
    enrolled_number: int = Field(default=0, description="选课人数")
    allowed_number: int = Field(default=80, description="课容量")
    course_info: Optional[str] = Field(default=None, description="课程简介")
    classes: list[CourseClassInfo] = Field(default_factory=list, description="关联班级")
    class_names: str = Field(default="", description="班级名称（逗号分隔）")
    total_students: int = Field(default=0, description="关联班级学生总数")
    chapters: list[ChapterInfo] = Field(default_factory=list, description="章节列表")


class CourseListItem(BaseModel):
    """Simplified course info for list views."""

    course_id: str
    course_name: str
    semester: str = ""
    enrolled_number: int = 0
    classes: list[CourseClassInfo] = Field(default_factory=list)
    class_names: str = ""
    total_students: int = 0
