"""Tests for the Analytics Agent (src/agents/analytics.py) and analytics tools."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.analytics import (
    _parse_json,
    analytics_node,
    plan_analysis,
    execute_plan,
    synthesize_insights,
    DEFAULT_STEPS,
    STEP_FUNCTIONS,
)
from src.models.analytics import (
    BehaviorSummary,
    KnowledgePointScore,
    LearningAnalytics,
    ProgressComparison,
    TeachingSuggestions,
)


# ── Model tests ──────────────────────────────────────────────


class TestAnalyticsModels:
    def test_knowledge_point_score(self) -> None:
        kp = KnowledgePointScore(topic_id="TP001", title="工程伦理", avg_score_rate=0.5)
        assert kp.is_weak is False  # default
        kp2 = KnowledgePointScore(topic_id="TP002", title="团队协作", avg_score_rate=0.3, is_weak=True)
        assert kp2.is_weak is True

    def test_behavior_summary(self) -> None:
        bs = BehaviorSummary(total_study_minutes=120, active_student_count=15, engagement_score=75)
        assert bs.avg_study_minutes_per_student == 0  # default

    def test_progress_comparison(self) -> None:
        pc = ProgressComparison(
            planned_chapters=32, completed_chapters=20,
            planned_progress_rate=1.0, actual_progress_rate=0.625, is_behind=True,
        )
        assert pc.is_behind is True

    def test_teaching_suggestions(self) -> None:
        ts = TeachingSuggestions(
            pace_suggestion="适当放慢进度",
            content_suggestions=["增加工程伦理案例"],
        )
        assert ts.pace_suggestion == "适当放慢进度"

    def test_learning_analytics(self) -> None:
        report = LearningAnalytics(
            report_id="R001", course_id="CRS001", student_count=20,
            overall_avg_score=75.5,
        )
        assert report.student_count == 20
        assert report.weak_points == []


# ── Parse tests ──────────────────────────────────────────────


class TestParseJson:
    def test_valid(self) -> None:
        raw = json.dumps({
            "pace_suggestion": "建议放慢进度",
            "content_suggestions": ["加强案例分析"],
            "method_suggestions": ["增加小组讨论"],
            "resource_suggestions": ["补充视频资料"],
            "engagement_suggestions": ["增加互动环节"],
        })
        result = _parse_json(raw)
        assert result is not None
        assert result["pace_suggestion"] == "建议放慢进度"

    def test_markdown_fenced(self) -> None:
        inner = json.dumps({"pace_suggestion": "OK"})
        raw = f"```json\n{inner}\n```"
        result = _parse_json(raw)
        assert result is not None

    def test_invalid(self) -> None:
        assert _parse_json("不是JSON") == {}


# ── plan_analysis tests ──────────────────────────────────────


class TestPlanAnalysis:
    @pytest.mark.asyncio
    async def test_full_report_keywords(self) -> None:
        """Full report keywords should select all default steps."""
        state = {"user_message": "给我完整的学情报告", "course_id": "CRS001"}
        result = await plan_analysis(state)
        assert result["analysis_plan"] == DEFAULT_STEPS

    @pytest.mark.asyncio
    async def test_empty_message_uses_defaults(self) -> None:
        """Empty user message should select all default steps."""
        state = {"user_message": "", "course_id": "CRS001"}
        result = await plan_analysis(state)
        assert result["analysis_plan"] == DEFAULT_STEPS

    @pytest.mark.asyncio
    async def test_llm_selects_steps(self) -> None:
        """LLM should select specific steps for targeted queries."""
        state = {"user_message": "哪些知识点掌握最差", "course_id": "CRS001"}

        mock_llm = AsyncMock()
        mock_llm.ainvoke.return_value = MagicMock(
            content=json.dumps({"steps": ["identify_weak_points"], "reasoning": "只需识别薄弱点"})
        )
        with patch("src.agents.analytics.get_llm", return_value=mock_llm):
            result = await plan_analysis(state)

        assert "identify_weak_points" in result["analysis_plan"]
        assert len(result["analysis_plan"]) <= 2  # at most 2 steps

    @pytest.mark.asyncio
    async def test_dependency_enforcement(self) -> None:
        """per_lecture_mastery should auto-include identify_weak_points."""
        state = {"user_message": "各讲掌握度如何", "course_id": "CRS001"}

        mock_llm = AsyncMock()
        mock_llm.ainvoke.return_value = MagicMock(
            content=json.dumps({"steps": ["per_lecture_mastery"], "reasoning": "需要讲次掌握度"})
        )
        with patch("src.agents.analytics.get_llm", return_value=mock_llm):
            result = await plan_analysis(state)

        plan = result["analysis_plan"]
        assert "per_lecture_mastery" in plan
        assert "identify_weak_points" in plan
        # identify_weak_points should come before per_lecture_mastery
        assert plan.index("identify_weak_points") < plan.index("per_lecture_mastery")


# ── analytics_node tests ─────────────────────────────────────

MOCK_SCORE_DATA = {
    "student_count": 20,
    "overall_avg": 72.5,
    "overall_max": 95.0,
    "overall_min": 45.0,
    "student_scores": [],
}

MOCK_BEHAVIOR_DATA = {
    "total_study_minutes": 1200,
    "avg_study_minutes_per_student": 60,
    "active_student_count": 18,
    "engagement_score": 75,
}

MOCK_PROGRESS_DATA = {
    "planned_chapters": 32,
    "completed_chapters": 20,
    "planned_progress_rate": 1.0,
    "actual_progress_rate": 0.625,
    "is_behind": True,
}

MOCK_WEAK_POINTS = [
    {"topic_id": "TP004", "title": "工程伦理基础", "avg_score_rate": 0.45,
     "attempt_count": 15, "is_weak": True, "prerequisite_titles": []},
    {"topic_id": "TP010", "title": "跨文化沟通", "avg_score_rate": 0.55,
     "attempt_count": 10, "is_weak": True, "prerequisite_titles": ["沟通技巧"]},
    {"topic_id": "TP001", "title": "职业素养概论", "avg_score_rate": 0.85,
     "attempt_count": 20, "is_weak": False, "prerequisite_titles": []},
]

MOCK_LLM_SUGGESTIONS = json.dumps({
    "pace_suggestion": "建议适当放慢工程伦理章节的教学进度",
    "content_suggestions": ["增加工程伦理的实际案例讨论", "补充跨文化沟通的实践练习"],
    "method_suggestions": ["采用案例教学法", "增加小组讨论环节"],
    "resource_suggestions": ["推荐《工程伦理导论》视频课程"],
    "engagement_suggestions": ["设置课堂投票互动"],
})


@pytest.mark.asyncio
async def test_analytics_node_success() -> None:
    """analytics_node generates report with all data sources."""
    state = {
        "course_id": "CRS001",
        "user_message": "看看班级学情",
        "agent_outputs": [],
        "errors": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_SUGGESTIONS)

    with (
        patch("src.agents.analytics.aggregate_scores", return_value=MOCK_SCORE_DATA),
        patch("src.agents.analytics.analyze_behavior", return_value=MOCK_BEHAVIOR_DATA),
        patch("src.agents.analytics.compare_progress", return_value=MOCK_PROGRESS_DATA),
        patch("src.agents.analytics.identify_weak_points", return_value=MOCK_WEAK_POINTS),
        patch("src.agents.analytics.get_llm", return_value=mock_llm),
    ):
        result = await analytics_node(state)

    assert result["current_agent"] == "analytics"
    report = result["analytics_report"]
    assert report["student_count"] == 20
    assert report["overall_avg_score"] == 72.5
    assert len(report["weak_points"]) == 2  # only is_weak=True
    assert report["progress"]["is_behind"] is True
    assert report["suggestions"]["pace_suggestion"] != ""
    assert result["agent_outputs"][0]["status"] == "success"


@pytest.mark.asyncio
async def test_analytics_node_no_course_id() -> None:
    """analytics_node returns skipped when no course_id."""
    state = {"course_id": "", "user_message": "分析学情", "agent_outputs": [], "errors": []}

    result = await analytics_node(state)
    assert result["current_agent"] == "analytics"
    assert result["agent_outputs"][0]["status"] == "skipped"


@pytest.mark.asyncio
async def test_analytics_node_all_tools_fail() -> None:
    """analytics_node handles all tool failures gracefully."""
    state = {"course_id": "CRS001", "user_message": "分析学情", "agent_outputs": [], "errors": []}

    async def _fail(*args, **kwargs):
        raise RuntimeError("DB error")

    mock_llm = AsyncMock()
    mock_llm.ainvoke.side_effect = RuntimeError("LLM error")

    with (
        patch("src.agents.analytics.aggregate_scores", side_effect=_fail),
        patch("src.agents.analytics.analyze_behavior", side_effect=_fail),
        patch("src.agents.analytics.compare_progress", side_effect=_fail),
        patch("src.agents.analytics.identify_weak_points", side_effect=_fail),
        patch("src.agents.analytics.get_llm", return_value=mock_llm),
    ):
        result = await analytics_node(state)

    # Should still produce a report (with empty data), not crash
    assert result["current_agent"] == "analytics"
    report = result["analytics_report"]
    assert report["student_count"] == 0
    assert result["agent_outputs"][0]["status"] == "success"


@pytest.mark.asyncio
async def test_analytics_node_llm_failure_suggestions_empty() -> None:
    """analytics_node produces report even when LLM fails for suggestions."""
    state = {"course_id": "CRS001", "user_message": "分析学情", "agent_outputs": [], "errors": []}

    mock_llm = AsyncMock()
    mock_llm.ainvoke.side_effect = RuntimeError("timeout")

    with (
        patch("src.agents.analytics.aggregate_scores", return_value=MOCK_SCORE_DATA),
        patch("src.agents.analytics.analyze_behavior", return_value=MOCK_BEHAVIOR_DATA),
        patch("src.agents.analytics.compare_progress", return_value=MOCK_PROGRESS_DATA),
        patch("src.agents.analytics.identify_weak_points", return_value=MOCK_WEAK_POINTS),
        patch("src.agents.analytics.get_llm", return_value=mock_llm),
    ):
        result = await analytics_node(state)

    report = result["analytics_report"]
    assert report["student_count"] == 20
    # Suggestions should be empty defaults but report still exists
    assert report["suggestions"]["pace_suggestion"] == ""
    assert result["agent_outputs"][0]["status"] == "success"
