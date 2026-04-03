"""Pydantic models for Question / Exam generation domain."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ── New pipeline models (Rubric / Validation / Cognitive) ────────


class ScoringLevel(BaseModel):
    """A single scoring level within a rubric dimension."""

    level: str = Field(..., description="等级名称，如'优秀'/'良好'/'及格'/'不及格'")
    score_range: str = Field(..., description="分数区间，如'8-10'")
    description: str = Field(..., description="该等级的评分标准描述")


class RubricDimension(BaseModel):
    """A scoring dimension within a subjective question rubric."""

    dimension_name: str = Field(..., description="评分维度名称，如'概念准确性'")
    max_score: int = Field(..., description="该维度满分")
    scoring_criteria: list[ScoringLevel] = Field(default_factory=list, description="评分等级")


class SubjectiveRubric(BaseModel):
    """Rubric for subjective questions (short_answer / essay)."""

    total_score: int = Field(..., description="该题总分")
    scoring_dimensions: list[RubricDimension] = Field(default_factory=list, description="评分维度")
    sample_answer: str = Field(default="", description="参考答案要点")
    grading_notes: str = Field(default="", description="阅卷注意事项")


class QuestionValidation(BaseModel):
    """Validation result for a single question."""

    is_valid: bool = Field(default=True, description="是否通过校验")
    issues: list[str] = Field(default_factory=list, description="校验问题列表")
    similarity_score: float = Field(default=0.0, description="与题库最相似题目的相似度")
    similar_question_id: str = Field(default="", description="最相似题目 ID")
    grounding_score: float = Field(default=0.0, description="RAG 锚定度评分 (0-1)")


class CognitiveDistribution(BaseModel):
    """Bloom's taxonomy cognitive level distribution."""

    remember: float = Field(default=0.15, description="记忆")
    understand: float = Field(default=0.25, description="理解")
    apply: float = Field(default=0.30, description="应用")
    analyze: float = Field(default=0.20, description="分析")
    evaluate: float = Field(default=0.10, description="评价")
    create: float = Field(default=0.0, description="创造")


class QuestionType(str, Enum):
    """Supported question types."""

    CHOICE = "choice"
    FILL = "fill"
    TRUE_FALSE = "true_false"
    SHORT_ANSWER = "short_answer"
    ESSAY = "essay"


class Difficulty(str, Enum):
    """Question difficulty levels."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class BloomLevel(str, Enum):
    """Bloom's taxonomy cognitive levels."""

    REMEMBER = "remember"
    UNDERSTAND = "understand"
    APPLY = "apply"
    ANALYZE = "analyze"
    EVALUATE = "evaluate"
    CREATE = "create"


BLOOM_LABEL_MAP: dict[str, BloomLevel] = {
    "记忆": BloomLevel.REMEMBER,
    "理解": BloomLevel.UNDERSTAND,
    "应用": BloomLevel.APPLY,
    "分析": BloomLevel.ANALYZE,
    "评价": BloomLevel.EVALUATE,
    "创造": BloomLevel.CREATE,
}


class Question(BaseModel):
    """A single exam question."""

    question_id: str = Field(..., description="题目唯一 ID，如 Q001")
    type: QuestionType = Field(..., description="题型")
    difficulty: Difficulty = Field(default=Difficulty.MEDIUM, description="难度")
    bloom_level: str = Field(default="understand", description="布隆姆认知层次")
    knowledge_point_ids: list[str] = Field(default_factory=list, description="关联知识点 ID")
    stem: str = Field(..., description="题干")
    options: list[str] = Field(default_factory=list, description="选项（选择题必填）")
    answer: str = Field(..., description="标准答案")
    explanation: str = Field(default="", description="答案解析")
    score: int = Field(default=10, description="分值")

    # ── New pipeline fields ──────────────────────────────────────
    knowledge_point_id: str = Field(default="", description="主要关联知识点 ID（单数）")
    knowledge_point_name: str = Field(default="", description="主要关联知识点名称")
    source_chunk_ids: list[str] = Field(default_factory=list, description="RAG 锚定 chunk IDs")
    source_chunks_text: list[str] = Field(default_factory=list, description="锚定 chunk 文本")
    rubric: Optional[SubjectiveRubric] = Field(default=None, description="主观题评分标准")
    validation_result: Optional[QuestionValidation] = Field(default=None, description="校验结果")
    ai_difficulty_assessment: str = Field(default="", description="AI 难度评估说明")
    is_teacher_edited: bool = Field(default=False, description="教师是否手动编辑过")
    usage_count: int = Field(default=0, description="被使用次数")
    avg_correct_rate: Optional[float] = Field(default=None, description="平均正确率")
    origin: str = Field(default="ai_generated", description="来源: ai_generated / teacher_created / bank_reused")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="创建时间")
    needs_regeneration: bool = Field(default=False, description="是否需要重新生成")
    reflection_issues: str = Field(default="", description="审查发现的问题")


class QuestionTypeDistribution(BaseModel):
    """Distribution of question types."""

    choice: float = Field(default=0.4, description="选择题比例")
    fill: float = Field(default=0.2, description="填空题比例")
    true_false: float = Field(default=0.0, description="判断题比例")
    short_answer: float = Field(default=0.25, description="简答题比例")
    essay: float = Field(default=0.15, description="论述题比例")


class DifficultyDistribution(BaseModel):
    """Distribution of difficulty levels."""

    easy: float = Field(default=0.3, description="易占比")
    medium: float = Field(default=0.5, description="中占比")
    hard: float = Field(default=0.2, description="难占比")


class QuestionGenerationConfig(BaseModel):
    """Configuration for question generation request."""

    question_count: int = Field(default=10, ge=1, le=50, description="生成题目数量")
    type_dist: QuestionTypeDistribution = Field(default_factory=QuestionTypeDistribution)
    difficulty_dist: DifficultyDistribution = Field(default_factory=DifficultyDistribution)
    bloom_levels: list[str] = Field(
        default_factory=lambda: ["remember", "understand", "apply", "analyze"],
        description="要求覆盖的布隆姆层次",
    )


class QuestionSet(BaseModel):
    """A set of generated questions."""

    question_set_id: str = Field(..., description="题集 ID")
    course_id: str = Field(default="", description="所属课程 ID")
    chapter: str = Field(default="", description="所属章节")
    knowledge_point_ids: list[str] = Field(default_factory=list, description="覆盖的知识点")
    questions: list[Question] = Field(default_factory=list, description="题目列表")
    total_score: int = Field(default=0, description="总分")
    coverage_rate: float = Field(default=0.0, description="知识点覆盖率 (0-1)")
    config: Optional[QuestionGenerationConfig] = Field(default=None, description="生成配置")

    def compute_total_score(self) -> int:
        """Compute and set total_score from questions."""
        self.total_score = sum(q.score for q in self.questions)
        return self.total_score

    def compute_coverage(self, target_kp_ids: list[str]) -> float:
        """Compute knowledge point coverage rate."""
        if not target_kp_ids:
            self.coverage_rate = 1.0
            return 1.0
        covered = set()
        for q in self.questions:
            covered.update(q.knowledge_point_ids)
        self.coverage_rate = len(covered & set(target_kp_ids)) / len(target_kp_ids)
        return self.coverage_rate


class LegacyExamTemplate(BaseModel):
    """Teacher-configurable exam template specifying per-type question counts and scores."""

    choice_count: int = Field(default=0, ge=0, description="选择题数量")
    fill_count: int = Field(default=0, ge=0, description="填空题数量")
    true_false_count: int = Field(default=0, ge=0, description="判断题数量")
    short_answer_count: int = Field(default=0, ge=0, description="简答题数量")
    essay_count: int = Field(default=0, ge=0, description="论述题数量")
    choice_score: int = Field(default=5, ge=0, description="每道选择题分值")
    fill_score: int = Field(default=5, ge=0, description="每道填空题分值")
    true_false_score: int = Field(default=3, ge=0, description="每道判断题分值")
    short_answer_score: int = Field(default=10, ge=0, description="每道简答题分值")
    essay_score: int = Field(default=20, ge=0, description="每道论述题分值")

    @property
    def total_count(self) -> int:
        """Total number of questions."""
        return (
            self.choice_count + self.fill_count + self.true_false_count
            + self.short_answer_count + self.essay_count
        )

    @property
    def total_score(self) -> int:
        """Total score of the exam."""
        return (
            self.choice_count * self.choice_score
            + self.fill_count * self.fill_score
            + self.true_false_count * self.true_false_score
            + self.short_answer_count * self.short_answer_score
            + self.essay_count * self.essay_score
        )


# Backward-compatible alias
ExamTemplate = LegacyExamTemplate


class ExamGenerateRequest(BaseModel):
    """Request body for POST /exam/generate with template-based generation."""

    course_id: str = Field(default="", description="课程 ID")
    chapter: str = Field(default="", description="章节")
    topic: str = Field(default="", description="主题描述")
    outline_id: str = Field(default="", description="大纲讲次 ID")
    exam_template: ExamTemplate = Field(default_factory=ExamTemplate, description="试卷模板")
    difficulty_dist: DifficultyDistribution = Field(
        default_factory=DifficultyDistribution, description="难度分布"
    )
    teaching_plan: Optional[dict] = Field(default=None, description="关联教案（从教案页面传入）")


# ── New pipeline models ──────────────────────────────────────────


class ExamPreset(BaseModel):
    """New-pipeline exam preset template."""

    template_id: str = Field(..., description="模板 ID")
    name: str = Field(..., description="模板名称")
    description: str = Field(default="", description="模板描述")
    question_types: dict[str, int] = Field(
        default_factory=dict, description="题型数量映射，如 {'choice': 10, 'fill': 5}"
    )
    difficulty: DifficultyDistribution = Field(default_factory=DifficultyDistribution)
    cognitive: CognitiveDistribution = Field(default_factory=CognitiveDistribution)
    total_score: int = Field(default=100, description="总分")
    time_limit_minutes: int = Field(default=60, description="时间限制（分钟）")
    knowledge_coverage: str = Field(
        default="balanced", description="知识点覆盖策略: balanced / weakness_focused / custom"
    )


class QuestionOutlineItem(BaseModel):
    """A single item in the question generation outline (stage 1 output)."""

    index: int = Field(..., description="题目序号")
    question_type: str = Field(..., description="题型: choice/fill/true_false/short_answer/essay")
    knowledge_point_id: str = Field(default="", description="知识点 ID")
    knowledge_point_name: str = Field(default="", description="知识点名称")
    difficulty: str = Field(default="medium", description="难度: easy/medium/hard")
    cognitive_level: str = Field(default="understand", description="认知层次")
    description_hint: str = Field(default="", description="出题方向提示")
    score: int = Field(default=0, description="分值")
    source_chunk_ids: list[str] = Field(default_factory=list, description="RAG 锚定 chunk IDs")


class QuestionBankEntry(BaseModel):
    """A question stored in the question bank (MongoDB + ChromaDB)."""

    question_id: str = Field(..., description="题目 ID")
    course_id: str = Field(default="", description="课程 ID")
    question: Question = Field(..., description="完整题目")
    tags: list[str] = Field(default_factory=list, description="标签")
    quality_score: float = Field(default=0.0, description="质量评分 (0-1)")
    created_by: str = Field(default="", description="创建者 teacher_id")
    last_used_at: Optional[datetime] = Field(default=None, description="最后使用时间")


# ── New pipeline request models ──────────────────────────────────


class OutlineRequest(BaseModel):
    """Request body for POST /questions/outline."""

    course_id: str = Field(default="", description="课程 ID")
    lecture_title: str = Field(default="", description="讲次标题")
    knowledge_points: list[dict[str, str]] = Field(
        default_factory=list, description='知识点列表 [{"id": "TP001", "name": "xxx"}]'
    )
    template_id: str = Field(default="", description="预设模板 ID")
    question_types: Optional[dict[str, int]] = Field(default=None, description="自定义题型数量")
    difficulty: Optional[DifficultyDistribution] = Field(default=None, description="自定义难度分布")
    cognitive: Optional[CognitiveDistribution] = Field(default=None, description="自定义认知分布")
    knowledge_coverage: str = Field(default="balanced", description="覆盖策略")
    weak_points: list[str] = Field(default_factory=list, description="薄弱知识点 ID")
    use_bank: bool = Field(default=True, description="是否优先从题库复用")


class GenerateRequest(BaseModel):
    """Request body for POST /questions/generate."""

    course_id: str = Field(default="", description="课程 ID")
    outline: list[QuestionOutlineItem] = Field(default_factory=list, description="出题大纲")
    use_bank: bool = Field(default=True, description="是否优先从题库复用")


class ConfirmRequest(BaseModel):
    """Request body for POST /questions/confirm."""

    draft_id: str = Field(..., description="Redis draft ID")
    course_id: str = Field(default="", description="课程 ID")
    title: str = Field(default="", description="试卷标题")


class RegenerateRequest(BaseModel):
    """Request body for POST /questions/{id}/regenerate."""

    draft_id: str = Field(..., description="Redis draft ID")
    outline_item: QuestionOutlineItem = Field(..., description="要重新生成的大纲条目")
