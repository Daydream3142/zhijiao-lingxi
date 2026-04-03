"""Integration tests for the Analytics → Teaching Design / Question feedback loop."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── Test: Analytics saves feedback to Redis ──────────────────

MOCK_FEEDBACK = {
    "course_id": "CRS001",
    "weak_points": [
        {"topic_id": "TP004", "title": "工程伦理基础", "avg_score_rate": 0.45},
        {"topic_id": "TP010", "title": "跨文化沟通", "avg_score_rate": 0.55},
    ],
    "suggestions": {
        "pace_suggestion": "放慢进度",
        "content_suggestions": ["增加案例分析", "补充视频资料"],
        "method_suggestions": [],
        "resource_suggestions": [],
        "engagement_suggestions": [],
    },
}


@pytest.mark.asyncio
async def test_analytics_saves_feedback_to_redis() -> None:
    """analytics_node saves feedback:{course_id} to Redis after report generation."""
    from src.agents.analytics import analytics_node

    state = {
        "course_id": "CRS001",
        "user_message": "分析学情",
        "agent_outputs": [],
        "errors": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=json.dumps({
        "pace_suggestion": "放慢进度",
        "content_suggestions": ["增加案例"],
        "method_suggestions": [],
        "resource_suggestions": [],
        "engagement_suggestions": [],
    }))

    mock_redis_set = AsyncMock()

    with (
        patch("src.agents.analytics.aggregate_scores", return_value={
            "student_count": 20, "overall_avg": 72, "overall_max": 95,
            "overall_min": 45, "student_scores": [],
        }),
        patch("src.agents.analytics.analyze_behavior", return_value={
            "total_study_minutes": 0, "avg_study_minutes_per_student": 0,
            "active_student_count": 0, "engagement_score": 0,
        }),
        patch("src.agents.analytics.compare_progress", return_value={
            "planned_chapters": 32, "completed_chapters": 20,
            "planned_progress_rate": 1.0, "actual_progress_rate": 0.625, "is_behind": True,
        }),
        patch("src.agents.analytics.identify_weak_points", return_value=[
            {"topic_id": "TP004", "title": "工程伦理基础", "avg_score_rate": 0.45,
             "attempt_count": 15, "is_weak": True, "prerequisite_titles": []},
        ]),
        patch("src.agents.analytics.get_llm", return_value=mock_llm),
        patch("src.agents.analytics.save_analytics_feedback", mock_redis_set),
    ):
        result = await analytics_node(state)

    # Verify feedback was saved via centralized service
    mock_redis_set.assert_called_once()
    call_args = mock_redis_set.call_args
    assert call_args[0][0] == "CRS001"  # course_id
    weak_points = call_args[0][1]  # weak_points list
    assert len(weak_points) == 1
    assert weak_points[0]["topic_id"] == "TP004"


# ── Test: Teaching Design loads feedback ─────────────────────


@pytest.mark.asyncio
async def test_teaching_design_injects_feedback() -> None:
    """teaching_design_node loads feedback and injects weak points into prompt."""
    from src.agents.teaching_design import teaching_design_node

    state = {
        "user_message": "帮我设计工程伦理的教学方案",
        "course_id": "CRS001",
        "teacher_id": "TCH001",
        "teacher_profile": {},
        "memory_context": "",
        "teaching_plan": None,
    }

    mock_llm = AsyncMock()
    plan_json = json.dumps({
        "title": "工程伦理教案", "chapter": "CH02", "topic": "工程伦理",
        "objectives": [], "knowledge_points": ["TP004"],
        "key_concepts": [], "activities": [],
        "time_allocation": {"total_minutes": 90},
        "assessments": [], "homework": "", "reflection": "",
    })
    mock_llm.ainvoke.return_value = MagicMock(content=plan_json)

    captured_prompts: list = []

    original_ainvoke = mock_llm.ainvoke

    async def capture_ainvoke(prompt):
        captured_prompts.append(prompt)
        return await original_ainvoke(prompt)

    mock_llm.ainvoke = capture_ainvoke

    with (
        patch("src.agents.teaching_design.get_llm", return_value=mock_llm),
        patch("src.agents.teaching_design.get_course_syllabus", return_value={
            "course_name": "工程师职业素养", "subject_name": "工程伦理",
        }),
        patch("src.agents.teaching_design.get_teacher_profile_db", return_value=None),
        patch("src.agents.teaching_design.save_plan_draft", return_value="plan123"),
        patch("src.agents.teaching_design.commit_plan", return_value="plan123"),
        patch("src.agents.teaching_design.get_latest_analytics", return_value=MOCK_FEEDBACK),
        patch("src.agents.teaching_design._retrieve_similar_plans", return_value=[]),
    ):
        result = await teaching_design_node(state)

    assert result.get("teaching_plan") is not None

    # Verify the first prompt (generation) contained feedback info
    assert len(captured_prompts) >= 1
    generation_prompt_text = str(captured_prompts[0])
    assert "薄弱知识点" in generation_prompt_text or "工程伦理基础" in generation_prompt_text


# ── Test: Question Agent loads feedback and boosts weak kps ──


@pytest.mark.asyncio
async def test_question_node_boosts_weak_kps() -> None:
    """question_node loads feedback and adds weak kp_ids to the question set."""
    from src.agents.question import question_node

    state = {
        "teaching_plan": {
            "chapter": "CH02", "topic": "工程伦理",
            "knowledge_points": ["TP005"],  # only TP005 from plan
            "objectives": [],
        },
        "user_message": "出一套题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_questions = json.dumps([
        {"question_id": "Q001", "type": "choice", "difficulty": "easy",
         "bloom_level": "remember", "knowledge_point_ids": ["TP004"],
         "stem": "题目1", "options": ["A", "B", "C", "D"], "answer": "A",
         "explanation": "解析", "score": 10},
        {"question_id": "Q002", "type": "short_answer", "difficulty": "medium",
         "bloom_level": "understand", "knowledge_point_ids": ["TP005"],
         "stem": "题目2", "options": [], "answer": "答案",
         "explanation": "解析", "score": 15},
    ])

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=mock_questions)

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_knowledge_details", return_value=[
            {"topic_id": "TP004", "title": "工程伦理基础", "keywords": []},
            {"topic_id": "TP005", "title": "利益冲突", "keywords": []},
            {"topic_id": "TP010", "title": "跨文化沟通", "keywords": []},
        ]),
        patch("src.agents.question.get_latest_analytics", return_value=MOCK_FEEDBACK),
        patch("src.agents.question.reflect_questions", side_effect=lambda q, **kw: q),
    ):
        result = await question_node(state)

    qset = result["question_set"]
    # TP004 and TP010 from feedback should have been merged into kp_ids
    assert "TP004" in qset["knowledge_point_ids"]
    assert "TP010" in qset["knowledge_point_ids"]
    assert "TP005" in qset["knowledge_point_ids"]


# ── Test: No feedback available — graceful degradation ───────


@pytest.mark.asyncio
async def test_teaching_design_no_feedback() -> None:
    """teaching_design_node works fine when no feedback is available."""
    from src.agents.teaching_design import teaching_design_node

    state = {
        "user_message": "设计教案",
        "course_id": "CRS001",
        "teacher_id": "",
        "teacher_profile": {},
        "memory_context": "",
        "teaching_plan": None,
    }

    mock_llm = AsyncMock()
    plan_json = json.dumps({
        "title": "教案", "chapter": "CH01", "topic": "主题",
        "objectives": [], "knowledge_points": [],
        "key_concepts": [], "activities": [],
        "time_allocation": {"total_minutes": 90},
        "assessments": [], "homework": "", "reflection": "",
    })
    mock_llm.ainvoke.return_value = MagicMock(content=plan_json)

    with (
        patch("src.agents.teaching_design.get_llm", return_value=mock_llm),
        patch("src.agents.teaching_design.get_course_syllabus", return_value=None),
        patch("src.agents.teaching_design.get_teacher_profile_db", return_value=None),
        patch("src.agents.teaching_design.save_plan_draft", return_value="p1"),
        patch("src.agents.teaching_design.get_latest_analytics", return_value=None),
        patch("src.agents.teaching_design._retrieve_similar_plans", return_value=[]),
    ):
        result = await teaching_design_node(state)

    assert result.get("teaching_plan") is not None


# ── Test: Grading node invalidates analytics cache ────────


@pytest.mark.asyncio
async def test_grading_node_invalidates_analytics_cache() -> None:
    """grading_node should call invalidate_analytics_cache after grading."""
    from src.agents.grading import grading_node

    state = {
        "grading_input": [
            {"question_id": "Q001", "type": "choice", "stem": "题目",
             "answer": "A", "score": 10, "student_answer": "A"},
        ],
        "course_id": "CRS001",
        "agent_outputs": [],
        "errors": [],
    }

    mock_invalidate = AsyncMock()

    with patch(
        "src.services.analytics_cache_service.invalidate_analytics_cache",
        mock_invalidate,
    ):
        result = await grading_node(state)

    assert result["grading_result"] is not None
    mock_invalidate.assert_called_once_with("CRS001")


@pytest.mark.asyncio
async def test_question_node_no_feedback() -> None:
    """question_node works fine when no feedback is available."""
    from src.agents.question import question_node

    state = {
        "teaching_plan": None,
        "user_message": "出题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=json.dumps([
        {"question_id": "Q1", "type": "choice", "stem": "题", "answer": "A",
         "options": ["A", "B", "C", "D"], "score": 5},
    ]))

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_latest_analytics", return_value=None),
    ):
        result = await question_node(state)

    assert result["question_set"] is not None
