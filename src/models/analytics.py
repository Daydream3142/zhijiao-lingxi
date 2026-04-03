"""Pydantic models for the Learning Analytics domain."""

from __future__ import annotations

from pydantic import BaseModel, Field


class KnowledgePointScore(BaseModel):
    """Score statistics for a single knowledge point."""

    topic_id: str
    title: str = ""
    avg_score_rate: float = Field(default=0.0, description="平均得分率 (0-1)")
    attempt_count: int = Field(default=0, description="作答人次")
    is_weak: bool = Field(default=False, description="是否为薄弱知识点 (<0.6)")


class QuestionTypeStats(BaseModel):
    """Accuracy stats grouped by question type."""

    question_type: str
    accuracy_rate: float = Field(default=0.0, description="正确率 (0-1)")
    total_count: int = 0


class BehaviorSummary(BaseModel):
    """Aggregated learning behavior data."""

    total_study_minutes: float = 0
    avg_study_minutes_per_student: float = 0
    active_student_count: int = 0
    engagement_score: float = Field(default=0, description="课堂参与度 (0-100)")
    homework_completion: float = Field(default=0, description="作业完成率 (0-100)")
    discussion_activity: float = Field(default=0, description="讨论活跃度 (0-100)")
    self_study: float = Field(default=0, description="自主学习时长指数 (0-100)")


class ProgressComparison(BaseModel):
    """Planned vs actual course progress."""

    planned_chapters: int = 0
    completed_chapters: int = 0
    planned_progress_rate: float = Field(default=0.0, description="计划进度 (0-1)")
    actual_progress_rate: float = Field(default=0.0, description="实际进度 (0-1)")
    is_behind: bool = False


class TeachingSuggestions(BaseModel):
    """LLM-generated teaching adjustment suggestions."""

    pace_suggestion: str = ""
    content_suggestions: list[str] = Field(default_factory=list)
    method_suggestions: list[str] = Field(default_factory=list)
    resource_suggestions: list[str] = Field(default_factory=list)
    engagement_suggestions: list[str] = Field(default_factory=list)
    praise: list[str] = Field(default_factory=list, description="正面评价/表扬")


class LectureMastery(BaseModel):
    """Per-lecture mastery computed from matched topic scores."""

    outline_id: str = ""
    lecture_number: int = 0
    lecture_title: str = ""
    avg_score_rate: float = Field(default=0.0, description="平均得分率 (0-1)")
    topic_count: int = Field(default=0, description="匹配知识点数")
    is_weak: bool = Field(default=False, description="是否薄弱")


class LearningAnalytics(BaseModel):
    """Full learning analytics report."""

    report_id: str = Field(..., description="报告 ID")
    course_id: str = Field(default="", description="课程 ID")
    class_id: str = Field(default="", description="班级 ID")
    student_count: int = Field(default=0, description="班级人数")

    # Score analytics
    overall_avg_score: float = Field(default=0, description="全班平均分")
    overall_max_score: float = Field(default=0, description="全班最高分")
    overall_min_score: float = Field(default=0, description="全班最低分")
    pass_rate: float = Field(default=0, description="及格率 (0-1)")
    knowledge_scores: list[KnowledgePointScore] = Field(default_factory=list)
    question_type_stats: list[QuestionTypeStats] = Field(default_factory=list)
    weak_points: list[KnowledgePointScore] = Field(default_factory=list, description="薄弱知识点列表")

    # Behavior analytics
    behavior: BehaviorSummary = Field(default_factory=BehaviorSummary)

    # Progress
    progress: ProgressComparison = Field(default_factory=ProgressComparison)

    # Suggestions
    suggestions: TeachingSuggestions = Field(default_factory=TeachingSuggestions)

    # Per-lecture mastery
    lecture_mastery: list[LectureMastery] = Field(default_factory=list, description="按讲次掌握度")

    summary: str = Field(default="", description="综合摘要")
