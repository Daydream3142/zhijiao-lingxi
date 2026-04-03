"""End-to-end scenario tests and boundary case tests for the orchestrator workflow."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── Helpers ──────────────────────────────────────────────────────


def _mock_llm_response(content: str) -> AsyncMock:
    """Build a mock LLM that returns the given content on ainvoke."""
    mock_resp = MagicMock()
    mock_resp.content = content
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = mock_resp
    return mock_llm


SAMPLE_PLAN = {
    "title": "工程伦理基础",
    "chapter": "CH02",
    "topic": "伦理学基本概念",
    "knowledge_points": ["TP004", "TP005"],
    "key_concepts": ["伦理学"],
    "activities": [{"title": "讲授", "duration": "30分钟"}],
}

SAMPLE_QUESTION = {
    "question_id": "Q001",
    "type": "choice",
    "difficulty": "easy",
    "bloom_level": "remember",
    "knowledge_point_ids": ["TP004"],
    "stem": "工程伦理的核心原则是什么？",
    "options": ["A. 公众安全", "B. 利润最大化", "C. 速度优先", "D. 成本最低"],
    "answer": "A",
    "explanation": "工程伦理强调公众安全至上",
    "score": 10,
}

SAMPLE_RESOURCE = {
    "resource_id": "RES001",
    "score": 0.8,
    "text": "工程伦理教材",
    "metadata": {"resource_type": "document"},
    "sources": {"semantic"},
}


def _common_patches() -> list:
    """Return common patch objects for graph tests."""
    return [
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
        patch("src.services.memory_service.load_teacher_profile", new_callable=AsyncMock, return_value=None),
        patch("src.services.memory_service.load_memory_context", new_callable=AsyncMock, return_value=""),
        patch("src.services.memory_service.compress_dialogue_if_needed", new_callable=AsyncMock, return_value=False),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="plan123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock, return_value="plan123"),
        patch("src.agents.teaching_design.get_latest_analytics", new_callable=AsyncMock, return_value=None),
        patch("src.agents.question.get_latest_analytics", new_callable=AsyncMock, return_value=None),
        patch("src.agents.question.get_knowledge_details", new_callable=AsyncMock, return_value=[]),
        # Resource deps (none currently needed)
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


def _apply_patches(extra: list | None = None):
    """Create a combined ExitStack for patches."""
    import contextlib
    stack = contextlib.ExitStack()
    for p in _common_patches():
        stack.enter_context(p)
    for p in (extra or []):
        stack.enter_context(p)
    return stack


# ═══════════════════════════════════════════════════════════════════
# Scenario 1: Full lesson_plan pipeline (teaching_design → resource + question → aggregate)
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_scenario_full_lesson_plan() -> None:
    """Complete lesson plan scenario: intent → design → aggregate (no auto resource/question)."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "lesson_plan", "confidence": 0.9, "params": {"chapter": "工程伦理"}}')
    td_resp = _mock_llm_response(json.dumps(SAMPLE_PLAN, ensure_ascii=False))
    agg_resp = _mock_llm_response("已完成教案生成。")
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
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "帮我准备工程伦理的教学方案",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-s1",
        })

    assert result["intent"] == "lesson_plan"
    assert result["teaching_plan"] is not None
    assert result["teaching_plan"]["title"] == "工程伦理基础"
    assert len(result.get("resources", [])) == 0
    assert len(result["messages"]) >= 1


# ═══════════════════════════════════════════════════════════════════
# Scenario 2: find_resource intent (resource only, no teaching design)
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_scenario_find_resource() -> None:
    """Resource search scenario: intent → resource → aggregate."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "find_resource", "confidence": 0.9, "params": {"chapter": "项目管理"}}')
    resource_reasons = _mock_llm_response('["视频教学资料"]')
    agg_resp = _mock_llm_response("已为您找到相关资源。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        patch("src.rag.retriever.semantic_search", new_callable=AsyncMock, return_value=[SAMPLE_RESOURCE]),
        patch("src.agents.resource.get_llm", return_value=resource_reasons),
    ]):
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "有没有关于项目管理的视频资料",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-s2",
        })

    assert result["intent"] == "find_resource"
    # Resource node skips when no teaching_plan is present (expected behavior)
    # The agent_outputs should contain the resource agent's skipped status
    resource_outputs = [o for o in result.get("agent_outputs", []) if o.get("agent") == "resource"]
    assert len(resource_outputs) >= 1


# ═══════════════════════════════════════════════════════════════════
# Scenario 3: generate_exam intent
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_scenario_generate_exam() -> None:
    """Exam generation scenario: intent → question → aggregate."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "generate_exam", "confidence": 0.9, "params": {"chapter": "团队协作"}}')
    question_resp = _mock_llm_response(json.dumps([SAMPLE_QUESTION]))
    agg_resp = _mock_llm_response("已生成题目。")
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
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "出一套关于团队协作的测试题",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-s3",
        })

    assert result["intent"] == "generate_exam"
    assert result.get("question_set") is not None


# ═══════════════════════════════════════════════════════════════════
# Scenario 4: class_analytics intent
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_scenario_class_analytics() -> None:
    """Analytics scenario: intent → analytics → aggregate."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "class_analytics", "confidence": 0.9, "params": {}}')
    analytics_llm = _mock_llm_response(json.dumps({
        "progress_adjustment": "按计划推进",
        "content_focus": "加强薄弱环节",
        "method_optimization": "增加互动",
        "resource_allocation": "补充视频资源",
        "engagement_strategy": "小组讨论",
    }))
    agg_resp = _mock_llm_response("班级整体表现良好。")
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
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "看看班级最近的学习情况",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-s4",
        })

    assert result["intent"] == "class_analytics"
    assert result.get("analytics_report") is not None


# ═══════════════════════════════════════════════════════════════════
# Scenario 5: chat intent (general dialogue)
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_scenario_chat() -> None:
    """Chat scenario: intent → chat_node (no aggregation)."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("你好！我是智教灵犀，可以帮助您进行教学设计。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
    ]):
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "你好，你能做什么？",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-s5",
        })

    assert result["intent"] == "chat"
    assert any("assistant" == m.get("role") for m in result.get("messages", []))


# ═══════════════════════════════════════════════════════════════════
# Boundary case: empty user input
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_empty_input() -> None:
    """Empty user message should default to chat intent gracefully."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("请问有什么可以帮您？")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
    ]):
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "",
            "teacher_id": "",
            "course_id": "",
            "session_id": "test-empty",
        })

    assert result["intent"] == "chat"
    assert result.get("messages") is not None


# ═══════════════════════════════════════════════════════════════════
# Boundary case: very long user input
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_long_input() -> None:
    """Very long input should still be processed without crashing."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("收到您的消息。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    long_message = "请帮我设计一个关于工程伦理的教学方案，" * 500  # ~10k chars

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
    ]):
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": long_message,
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-long",
        })

    assert result["intent"] == "chat"
    assert result.get("messages") is not None


# ═══════════════════════════════════════════════════════════════════
# Boundary case: ambiguous/unknown intent
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_ambiguous_intent() -> None:
    """Ambiguous intent should fall back to chat without crashing."""
    from src.agents.orchestrator import build_orchestrator_graph as build_graph

    # LLM returns an invalid intent
    intent_resp = _mock_llm_response('{"intent": "unknown_action", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("我理解您的意思，可以帮您...")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    with _apply_patches([
        patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
    ]):
        graph = build_graph().compile()
        result = await graph.ainvoke({
            "user_message": "帮我做一些奇怪的事情",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "session_id": "test-ambiguous",
        })

    # Unknown intent → defaults to "chat"
    assert result["intent"] == "chat"


# ═══════════════════════════════════════════════════════════════════
# Boundary case: LLM timeout during intent classification
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_llm_timeout_intent() -> None:
    """LLM timeout in identify_intent should fail gracefully via _safe_node."""
    from src.agents.orchestrator import identify_intent

    timeout_llm = AsyncMock()
    timeout_llm.ainvoke.side_effect = TimeoutError("Request timed out")

    with (
        patch("src.agents.orchestrator.get_llm", return_value=timeout_llm),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        # identify_intent is not wrapped in _safe_node in the graph directly,
        # but we test it raises so the graph can handle it.
        with pytest.raises(TimeoutError):
            await identify_intent({
                "user_message": "帮我设计教案",
                "teacher_id": "TCH001",
                "session_id": "test-timeout",
            })


# ═══════════════════════════════════════════════════════════════════
# Boundary case: LLM timeout during teaching_design (safe_node wraps it)
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_agent_timeout_safe_node() -> None:
    """An agent timeout should be caught by _safe_node and produce error state."""
    from src.agents.orchestrator import _safe_node

    async def failing_node(state):
        raise TimeoutError("LLM timed out")

    safe = _safe_node("test_agent", failing_node)
    result = await safe({"user_message": "test"})

    assert result["current_agent"] == "test_agent"
    assert len(result["errors"]) == 1
    assert "test_agent" in result["errors"][0]["agent"]
    assert "timed out" in result["errors"][0]["error"]


# ═══════════════════════════════════════════════════════════════════
# Boundary case: LLM returns garbage (non-JSON) for intent
# ═══════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_boundary_intent_garbage_response() -> None:
    """Non-JSON LLM response for intent should default to chat."""
    from src.agents.orchestrator import identify_intent

    garbage_resp = _mock_llm_response("我不太理解你的意思，能再说一次吗？")

    with (
        patch("src.agents.orchestrator.get_llm", return_value=garbage_resp),
        patch("src.agents.orchestrator._save_session_status", new_callable=AsyncMock),
    ):
        result = await identify_intent({
            "user_message": "asdfghjkl",
            "teacher_id": "TCH001",
            "session_id": "test-garbage",
        })

    assert result["intent"] == "chat"


# ═══════════════════════════════════════════════════════════════════
# Deterministic summary builder
# ═══════════════════════════════════════════════════════════════════


class TestBuildDeterministicSummary:
    """Test _build_deterministic_summary edge cases."""

    def test_empty_outputs(self) -> None:
        """No agent outputs → returns None (fallback to LLM)."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({"agent_outputs": [], "errors": []})
        assert result is None

    def test_orchestrator_only(self) -> None:
        """Only orchestrator output → returns None."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "agent_outputs": [{"agent": "orchestrator", "action": "identify_intent"}],
            "errors": [],
        })
        assert result is None

    def test_teaching_design_success(self) -> None:
        """Teaching design success only → returns None (plan card shown directly, no summary line)."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "agent_outputs": [
                {"agent": "orchestrator", "action": "identify_intent"},
                {"agent": "teaching_design", "status": "success", "output": "已生成教案"},
            ],
            "errors": [],
        })
        # teaching_design is skipped in summary, only orchestrator remains → None
        assert result is None

    def test_error_in_outputs(self) -> None:
        """Agent error → deterministic summary mentions the error."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "agent_outputs": [
                {"agent": "resource", "status": "error", "output": "执行出错"},
            ],
            "errors": [{"agent": "resource", "error": "timeout"}],
        })
        assert result is not None
        assert "resource" in result
        assert "重试" in result

    def test_question_with_set(self) -> None:
        """Question set output → summary includes question count."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "intent": "generate_exam",
            "agent_outputs": [
                {"agent": "question", "status": "success", "output": "已出题"},
            ],
            "question_set": {
                "questions": [SAMPLE_QUESTION],
                "total_score": 10,
            },
            "errors": [],
        })
        assert result is not None
        assert "1 道题目" in result
        assert "10 分" in result

    def test_grading_result(self) -> None:
        """Grading result → summary includes accuracy."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "agent_outputs": [
                {"agent": "grading", "status": "success", "output": "已批改"},
            ],
            "grading_result": {"accuracy_rate": 0.85},
            "errors": [],
        })
        assert result is not None
        assert "85%" in result

    def test_resource_with_count(self) -> None:
        """Resource output → summary includes resource count."""
        from src.agents.orchestrator import _build_deterministic_summary
        result = _build_deterministic_summary({
            "intent": "find_resource",
            "agent_outputs": [
                {"agent": "resource", "status": "success", "output": "已推荐"},
            ],
            "resources": [{"resource_id": "RES001"}, {"resource_id": "RES002"}],
            "errors": [],
        })
        assert result is not None
        assert "2 个" in result
