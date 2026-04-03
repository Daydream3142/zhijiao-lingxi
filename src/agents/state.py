"""LangGraph shared AgentState definition."""

from __future__ import annotations

from operator import add
from typing import Annotated, Optional, TypedDict


class AgentState(TypedDict, total=False):
    """Shared state passed between all Agent nodes in the LangGraph workflow."""

    # ── User input ──────────────────────────────────────────────
    user_message: str
    teacher_id: str
    course_id: str
    class_id: Optional[str]
    session_id: str

    # ── Lecture / Outline context ───────────────────────────────
    outline_id: Optional[str]
    lecture_title: Optional[str]
    teacher_topics: Optional[list]
    matched_topic_ids: Optional[list]
    lecture_description: Optional[str]
    class_hours: Optional[int]
    reference_content: Optional[str]

    # ── Agent inter-communication ───────────────────────────────
    teaching_plan: Optional[dict]
    session_last_plan: Optional[dict]
    resources: Annotated[list, add]
    question_set: Optional[dict]
    grading_input: list  # items for grading (set by API before invoke)
    grading_result: Optional[dict]
    analytics_report: Optional[dict]

    # ── Resource type constraint ─────────────────────────────────
    requested_resource_type: Optional[str]  # video / document / ppt / image / audio / None

    # ── Control flow ────────────────────────────────────────────
    intent: str
    current_agent: str
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]

    # ── Multi-intent (5.E) ────────────────────────────────────
    parallel_intents: Optional[list[str]]

    # ── Conversation history ────────────────────────────────────
    messages: list

    # ── Memory ──────────────────────────────────────────────────
    teacher_profile: Optional[dict]
    memory_context: Optional[str]

    # ── Version continuity ────────────────────────────────────
    prior_plan_id: Optional[str]
    prior_version: Optional[int]

    # ── ToT plan variants ────────────────────────────────────
    plan_variants: Optional[list]        # ToT 方案列表
    selected_variant: Optional[int]      # 教师选择的方案序号

    # ── Knowledge context (shared across agents) ─────────────
    knowledge_titles: Optional[list]  # [{topic_id, title, ...}] from Neo4j


# ── Per-agent lightweight State TypedDicts for independent sub-graphs ──


class TeachingDesignState(TypedDict, total=False):
    """State for the independent Teaching Design sub-graph."""

    user_message: str
    teacher_id: str
    course_id: str
    class_id: Optional[str]
    session_id: str
    teaching_plan: Optional[dict]
    teacher_profile: Optional[dict]
    memory_context: Optional[str]
    messages: list
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]

    # ── Lecture / Outline context ───────────────────────────────
    outline_id: Optional[str]
    lecture_title: Optional[str]
    teacher_topics: Optional[list]
    matched_topic_ids: Optional[list]
    lecture_description: Optional[str]
    class_hours: Optional[int]
    reference_content: Optional[str]
    reference_plans: Optional[list]

    # ── Version continuity ────────────────────────────────────
    prior_plan_id: Optional[str]
    prior_version: Optional[int]

    # ── Reflection ───────────────────────────────────────────────
    reflection_score: Optional[float]
    reflection_feedback: Optional[str]
    reflection_attempts: Optional[int]
    reflection_dimensions: Optional[dict]
    knowledge_titles: Optional[list]  # [{topic_id, title, description, ...}]

    # ── ToT plan variants ────────────────────────────────────
    plan_variants: Optional[list]
    selected_variant: Optional[int]


class QuestionState(TypedDict, total=False):
    """State for the independent Question sub-graph."""

    user_message: str
    course_id: str
    class_id: Optional[str]
    session_id: str
    teacher_id: str
    teaching_plan: Optional[dict]
    exam_template: Optional[dict]
    question_set: Optional[dict]
    knowledge_details: list
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]

    # ── Lecture / Outline context ───────────────────────────────
    outline_id: Optional[str]
    lecture_title: Optional[str]
    teacher_topics: Optional[list]
    matched_topic_ids: Optional[list]
    reference_content: Optional[str]

    # ── New pipeline fields ─────────────────────────────────────
    knowledge_points: list           # [{"id": "KP001", "name": "xxx"}, ...]
    question_types: Optional[dict]   # {"choice": 10, "fill": 5, ...}
    difficulty_dist: Optional[dict]
    cognitive_dist: Optional[dict]
    knowledge_coverage: str
    weak_points: list
    use_bank: bool
    outline: list                    # QuestionOutlineItem dicts
    source_chunks: dict              # kp_id -> chunks mapping
    bank_questions: list
    questions: list                  # final Question dicts
    validation_summary: Optional[dict]
    question_reflection: Optional[dict]


class ResourceState(TypedDict, total=False):
    """State for the independent Resource sub-graph."""

    user_message: str
    teacher_id: str
    course_id: str
    class_id: Optional[str]
    teaching_plan: Optional[dict]
    resources: Annotated[list, add]
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]

    # ── Lecture / Outline context ───────────────────────────────
    lecture_title: Optional[str]
    teacher_topics: Optional[list]
    matched_topic_ids: Optional[list]

    # ── Resource type constraint ─────────────────────────────────
    requested_resource_type: Optional[str]  # video / document / ppt / image / audio / None


class GradingState(TypedDict, total=False):
    """State for the independent Grading sub-graph."""

    course_id: str
    class_id: Optional[str]
    teacher_id: str
    grading_input: list
    grading_result: Optional[dict]
    grading_reference: Optional[str]
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]


class AnalyticsState(TypedDict, total=False):
    """State for the independent Analytics sub-graph."""

    course_id: str
    class_id: Optional[str]
    user_message: str
    teacher_id: str
    analytics_report: Optional[dict]
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]

    # ── Plan-and-Solve (5.A) ──────────────────────────────────
    analysis_plan: Optional[list[str]]
    analysis_results: Optional[dict]
    analysis_reasoning: Optional[str]


class OrchestrationState(TypedDict, total=False):
    """State for the explicit pipeline orchestration sub-graph."""

    user_message: str
    teacher_id: str
    course_id: str
    class_id: Optional[str]
    session_id: str
    pipeline: list  # list of agent names to execute in order
    teaching_plan: Optional[dict]
    resources: Annotated[list, add]
    question_set: Optional[dict]
    grading_input: list
    grading_result: Optional[dict]
    analytics_report: Optional[dict]
    agent_outputs: Annotated[list, add]
    errors: Annotated[list, add]
    messages: list
    teacher_profile: Optional[dict]
    memory_context: Optional[str]

    # ── Lecture / Outline context ───────────────────────────────
    outline_id: Optional[str]
    lecture_title: Optional[str]
    teacher_topics: Optional[list]
    matched_topic_ids: Optional[list]

    # ── Resource type constraint ─────────────────────────────────
    requested_resource_type: Optional[str]  # video / document / ppt / image / audio / None

    # ── Version continuity ────────────────────────────────────
    prior_plan_id: Optional[str]
    prior_version: Optional[int]
