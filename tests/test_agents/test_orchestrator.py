"""Unit tests for the Orchestrator Agent (Mock LLM)."""

from __future__ import annotations

import contextlib
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.orchestrator import (
    build_orchestrator_graph,
    identify_intent,
    load_memory,
    route_by_intent,
)


def _make_state(**overrides) -> dict:
    """Build a minimal AgentState dict for testing."""
    base = {
        "user_message": "你好",
        "session_id": "test-session",
        "course_id": "CRS001",
        "teacher_id": "TCH001",
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }
    base.update(overrides)
    return base


def _mock_llm_response(content: str) -> AsyncMock:
    """Create a mock LLM that returns *content*."""
    mock_resp = MagicMock()
    mock_resp.content = content
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = mock_resp
    return mock_llm


def _common_patches() -> list:
    """Return patch objects for mocks shared across all full-graph tests."""
    return [
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
        patch("src.services.memory_service.load_teacher_profile", new_callable=AsyncMock, return_value=None),
        patch("src.services.memory_service.load_memory_context", new_callable=AsyncMock, return_value=""),
        patch("src.services.memory_service.compress_dialogue_if_needed", new_callable=AsyncMock, return_value=False),
        # Teaching design deps
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="plan123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock, return_value="plan123"),
        patch("src.agents.teaching_design.get_latest_analytics", new_callable=AsyncMock, return_value=None),
        # Question deps
        patch("src.agents.question.get_latest_analytics", new_callable=AsyncMock, return_value=None),
        patch("src.agents.question.get_knowledge_details", new_callable=AsyncMock, return_value=[]),
        # Resource deps (none currently needed)
        # Analytics deps
        patch("src.agents.analytics.aggregate_scores", new_callable=AsyncMock, return_value={
            "student_count": 20, "overall_avg": 72, "overall_max": 95,
            "overall_min": 45, "student_scores": [],
        }),
        patch("src.agents.analytics.analyze_behavior", new_callable=AsyncMock, return_value={
            "total_study_minutes": 0, "avg_study_minutes_per_student": 0,
            "active_student_count": 0, "engagement_score": 0,
        }),
        patch("src.agents.analytics.compare_progress", new_callable=AsyncMock, return_value={
            "planned_chapters": 32, "completed_chapters": 20,
            "planned_progress_rate": 1.0, "actual_progress_rate": 0.625, "is_behind": True,
        }),
        patch("src.agents.analytics.identify_weak_points", new_callable=AsyncMock, return_value=[]),
        patch("src.agents.analytics.save_analytics_feedback", new_callable=AsyncMock),
    ]


def _apply_patches(extra: list | None = None) -> contextlib.ExitStack:
    """Enter all common patches + extras, return the ExitStack."""
    stack = contextlib.ExitStack()
    for p in _common_patches():
        stack.enter_context(p)
    for p in (extra or []):
        stack.enter_context(p)
    return stack


# ── identify_intent ───────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_msg, expected_intent",
    [
        ("帮我准备下周工程伦理这一章的教学设计", "lesson_plan"),
        ("有没有关于项目管理的视频资料", "find_resource"),
        ("出一套关于团队协作的测试题", "generate_exam"),
        ("帮我批改学生的作业", "grade_assignment"),
        ("看看班级最近的学习情况怎么样", "class_analytics"),
        ("你好，你能做什么", "chat"),
    ],
)
async def test_identify_intent_classifies_correctly(
    user_msg: str, expected_intent: str
) -> None:
    """LLM should return the correct intent for each sample message."""
    llm_output = json.dumps({"intent": expected_intent, "confidence": 0.9, "params": {"detail": "test"}})
    mock_llm = _mock_llm_response(llm_output)

    with (
        patch("src.agents.orchestrator.get_llm", return_value=mock_llm),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        result = await identify_intent(_make_state(user_message=user_msg))

    assert result["intent"] == expected_intent


@pytest.mark.asyncio
async def test_identify_intent_defaults_to_chat_on_bad_json() -> None:
    """If LLM returns unparseable JSON, intent should default to 'chat'."""
    mock_llm = _mock_llm_response("这不是JSON")

    with (
        patch("src.agents.orchestrator.get_llm", return_value=mock_llm),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        result = await identify_intent(_make_state())

    assert result["intent"] == "chat"


@pytest.mark.asyncio
async def test_identify_intent_defaults_on_unknown_intent() -> None:
    """If LLM returns an invalid intent value, should default to 'chat'."""
    mock_llm = _mock_llm_response('{"intent": "unknown_intent", "confidence": 0.8, "params": {}}')

    with (
        patch("src.agents.orchestrator.get_llm", return_value=mock_llm),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        result = await identify_intent(_make_state())

    assert result["intent"] == "chat"


@pytest.mark.asyncio
async def test_identify_intent_handles_markdown_code_block() -> None:
    """LLM may wrap JSON in ```json blocks; we should still parse it."""
    wrapped = '```json\n{"intent": "lesson_plan", "confidence": 0.9, "params": {}}\n```'
    mock_llm = _mock_llm_response(wrapped)

    with (
        patch("src.agents.orchestrator.get_llm", return_value=mock_llm),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        result = await identify_intent(_make_state())

    assert result["intent"] == "lesson_plan"


# ── load_memory ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_load_memory_populates_state() -> None:
    """load_memory should populate teacher_profile and memory_context."""
    profile = {"teacher_id": "TCH001", "style": "讨论式"}
    context = "上次讨论了工程伦理"

    with (
        patch(
            "src.services.memory_service.load_teacher_profile",
            new_callable=AsyncMock, return_value=profile,
        ),
        patch(
            "src.services.memory_service.load_memory_context",
            new_callable=AsyncMock, return_value=context,
        ),
    ):
        result = await load_memory(_make_state())

    assert result["teacher_profile"] == profile
    assert result["memory_context"] == context


@pytest.mark.asyncio
async def test_load_memory_handles_empty_teacher_id() -> None:
    """When teacher_id is empty, should return None/empty without errors."""
    result = await load_memory(_make_state(teacher_id=""))

    assert result["teacher_profile"] is None
    assert result["memory_context"] == ""


@pytest.mark.asyncio
async def test_load_memory_handles_service_error() -> None:
    """Should not crash if memory_service raises an exception."""
    with (
        patch(
            "src.services.memory_service.load_teacher_profile",
            new_callable=AsyncMock, side_effect=RuntimeError("DB down"),
        ),
        patch(
            "src.services.memory_service.load_memory_context",
            new_callable=AsyncMock, side_effect=RuntimeError("Chroma down"),
        ),
    ):
        result = await load_memory(_make_state())

    assert result["teacher_profile"] is None
    assert result["memory_context"] == ""


# ── route_by_intent ───────────────────────────────────────────


@pytest.mark.parametrize(
    "intent, expected_node",
    [
        ("lesson_plan", "teaching_design"),
        ("find_resource", "resource"),
        ("generate_exam", "question"),
        ("grade_assignment", "grading"),
        ("class_analytics", "analytics"),
        ("chat", "chat"),
        ("clarify", "clarify"),
        ("parallel", "parallel_execute"),
        ("", "chat"),  # empty defaults to chat
    ],
)
def test_route_by_intent(intent: str, expected_node: str) -> None:
    """route_by_intent should map each intent to the correct node name."""
    state = _make_state(intent=intent)
    assert route_by_intent(state) == expected_node


# ── Full graph: chat flow ─────────────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_graph_chat_flow() -> None:
    """Full graph: chat intent -> load_memory -> identify_intent -> chat -> END."""
    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("你好！我是智教灵犀，可以帮你备课。")
    call_count = 0

    def get_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=get_llm_side_effect),
    ]):
        workflow = build_orchestrator_graph().compile()
        result = await workflow.ainvoke(_make_state(user_message="你好"))

    assert result["intent"] == "chat"
    assert any(m["role"] == "assistant" for m in result["messages"])


# ── Full graph: lesson_plan flow (parallel resource + question) ──


@pytest.mark.asyncio
async def test_orchestrator_graph_lesson_plan_flow() -> None:
    """Full graph: lesson_plan -> teaching_design -> aggregate -> END (no auto resource/question)."""
    sample_plan = {
        "title": "工程伦理基础", "chapter": "CH02", "topic": "伦理学基本概念",
        "knowledge_points": ["TP004"], "key_concepts": ["伦理学"],
        "activities": [{"title": "讲授"}],
    }
    intent_resp = _mock_llm_response('{"intent": "lesson_plan", "confidence": 0.9, "params": {"chapter": "CH02"}}')
    td_resp = _mock_llm_response(json.dumps(sample_plan, ensure_ascii=False))
    agg_resp = _mock_llm_response("已为您生成教案「工程伦理基础」。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        patch("src.agents.teaching_design.get_llm", return_value=td_resp),
    ]):
        workflow = build_orchestrator_graph().compile()
        result = await workflow.ainvoke(
            _make_state(user_message="帮我设计工程伦理的教学方案")
        )

    assert result["intent"] == "lesson_plan"
    assert result["teaching_plan"] is not None
    assert result["teaching_plan"]["title"] == "工程伦理基础"
    # No auto resource/question after decoupling
    assert len(result.get("resources", [])) == 0
    agents_seen = {o["agent"] for o in result["agent_outputs"]}
    assert "orchestrator" in agents_seen
    assert "teaching_design" in agents_seen


# ── Full graph: generate_exam flow ────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_graph_generate_exam_flow() -> None:
    """Full graph: generate_exam -> question -> aggregate -> END."""
    intent_resp = _mock_llm_response('{"intent": "generate_exam", "confidence": 0.9, "params": {}}')
    question_resp = _mock_llm_response(json.dumps([
        {"question_id": "Q001", "type": "choice", "difficulty": "easy",
         "bloom_level": "remember", "knowledge_point_ids": ["TP004"],
         "stem": "题目1", "options": ["A", "B", "C", "D"], "answer": "A",
         "explanation": "解析", "score": 10},
    ]))
    agg_resp = _mock_llm_response("已生成 1 道题目。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        patch("src.agents.question.get_llm", return_value=question_resp),
    ]):
        workflow = build_orchestrator_graph().compile()
        result = await workflow.ainvoke(_make_state(user_message="出一套题"))

    assert result["intent"] == "generate_exam"
    assert result.get("question_set") is not None


# ── Full graph: class_analytics flow ──────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_graph_class_analytics_flow() -> None:
    """Full graph: class_analytics -> analytics -> aggregate -> END."""
    intent_resp = _mock_llm_response('{"intent": "class_analytics", "confidence": 0.9, "params": {}}')
    analytics_llm = _mock_llm_response(json.dumps({
        "pace_suggestion": "进度正常",
        "content_suggestions": [], "method_suggestions": [],
        "resource_suggestions": [], "engagement_suggestions": [],
    }))
    agg_resp = _mock_llm_response("班级学情分析完成。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        patch("src.agents.analytics.get_llm", return_value=analytics_llm),
    ]):
        workflow = build_orchestrator_graph().compile()
        result = await workflow.ainvoke(_make_state(user_message="查看学情"))

    assert result["intent"] == "class_analytics"
    assert result.get("analytics_report") is not None


# ── Full graph: find_resource flow ────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_graph_find_resource_flow() -> None:
    """Full graph: find_resource -> resource -> aggregate -> END."""
    intent_resp = _mock_llm_response('{"intent": "find_resource", "confidence": 0.9, "params": {}}')
    resource_reasons = _mock_llm_response('["相关教材"]')
    agg_resp = _mock_llm_response("已推荐 1 条资源。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    mock_retrieved = [{
        "resource_id": "RES001", "score": 0.8, "text": "伦理学教材",
        "metadata": {"resource_type": "document"}, "sources": {"semantic"},
    }]

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        patch("src.rag.retriever.semantic_search", new_callable=AsyncMock, return_value=mock_retrieved),
        patch("src.agents.resource.get_llm", return_value=resource_reasons),
    ]):
        workflow = build_orchestrator_graph().compile()
        result = await workflow.ainvoke(_make_state(user_message="找资源"))

    assert result["intent"] == "find_resource"
    # resource_node currently requires teaching_plan; without it, it returns "skipped"
    resource_outputs = [o for o in result["agent_outputs"] if o.get("agent") == "resource"]
    assert len(resource_outputs) >= 1


# ── Error-safe wrapper ────────────────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_error_safe_wrapper() -> None:
    """If an agent node raises, the safe wrapper should catch and return error state."""
    from src.agents.orchestrator import _safe_node

    async def failing_node(state):
        raise RuntimeError("boom")

    safe = _safe_node("test_agent", failing_node)
    result = await safe({})

    assert result["current_agent"] == "test_agent"
    assert len(result["errors"]) == 1
    assert "boom" in result["errors"][0]["error"]
    assert result["agent_outputs"][0]["status"] == "error"
