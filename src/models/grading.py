"""Pydantic models for the Grading / Assessment domain."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class DimensionScores(BaseModel):
    """Multi-dimension scores for subjective grading."""

    coverage: int = Field(default=0, ge=0, le=100, description="关键概念覆盖度")
    logic: int = Field(default=0, ge=0, le=100, description="逻辑结构")
    depth: int = Field(default=0, ge=0, le=100, description="观点深度")
    expression: int = Field(default=0, ge=0, le=100, description="表达规范")


class QuestionGradingResult(BaseModel):
    """Grading result for a single question."""

    question_id: str
    student_answer: str = ""
    score: float = Field(default=0, ge=0, description="得分")
    max_score: float = Field(default=10, ge=0, description="满分")
    is_correct: Optional[bool] = Field(default=None, description="客观题是否正确")
    dimension_scores: Optional[DimensionScores] = Field(default=None, description="主观题维度评分")
    deduction_reasons: list[str] = Field(default_factory=list, description="扣分原因")
    highlights: list[str] = Field(default_factory=list, description="亮点")
    confidence: float = Field(default=1.0, ge=0, le=1, description="置信度 (客观题=1.0)")
    needs_review: bool = Field(default=False, description="是否需要人工复核")
    grading_method: str = Field(default="rule", description="评分方式: rule / llm")
    student_feedback: str = Field(default="", description="面向学生的评语(50-100字)")
    grading_passes: int = Field(default=1, description="评分轮次 (1=单次, 2=二审)")


class GradingResult(BaseModel):
    """Aggregated grading result for a batch of questions."""

    grading_id: str = Field(..., description="批改任务 ID")
    question_set_id: str = Field(default="", description="题集 ID")
    student_id: str = Field(default="", description="学生 ID")
    results: list[QuestionGradingResult] = Field(default_factory=list)
    total_score: float = Field(default=0, description="总得分")
    max_total_score: float = Field(default=0, description="总满分")
    accuracy_rate: float = Field(default=0, description="正确率 (0-1)")
    avg_confidence: float = Field(default=1.0, description="平均置信度")
    needs_review_count: int = Field(default=0, description="需要人工复核的题目数")
    summary: str = Field(default="", description="综合评价")

    def compute_stats(self) -> None:
        """Compute aggregate statistics from individual results."""
        if not self.results:
            return
        self.total_score = sum(r.score for r in self.results)
        self.max_total_score = sum(r.max_score for r in self.results)
        correct_count = sum(1 for r in self.results if r.is_correct is True)
        objective_count = sum(1 for r in self.results if r.is_correct is not None)
        self.accuracy_rate = correct_count / objective_count if objective_count else 0
        self.avg_confidence = sum(r.confidence for r in self.results) / len(self.results)
        self.needs_review_count = sum(1 for r in self.results if r.needs_review)


class GradeRequestItem(BaseModel):
    """A single question + student answer pair for grading."""

    question_id: str
    type: str = Field(default="choice", description="题型: choice/fill/true_false/short_answer/essay")
    stem: str = Field(default="", description="题干")
    options: list[str] = Field(default_factory=list, description="选项（选择题）")
    answer: str = Field(..., description="标准答案")
    explanation: str = Field(default="", description="答案解析")
    score: int = Field(default=10, description="满分")
    student_answer: str = Field(..., description="学生作答")


class GradeRequest(BaseModel):
    """Request body for POST /exam/grade."""

    question_set_id: str = Field(default="", description="题集 ID（可选，用于关联）")
    student_id: str = Field(default="", description="学生 ID")
    items: list[GradeRequestItem] = Field(..., description="待批改题目列表")
