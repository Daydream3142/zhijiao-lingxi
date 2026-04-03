"""Tests for the Grading Agent (src/agents/grading.py) and grading tools."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.grading import (
    _parse_grading_json,
    grade_objective,
    grade_subjective,
    grading_node,
)
from src.agents.tools.grading_tools import exact_match_grade, keyword_extract, normalize_text
from src.models.grading import DimensionScores, GradingResult, QuestionGradingResult


# ── grading_tools tests ──────────────────────────────────────


class TestNormalizeText:
    def test_basic(self) -> None:
        assert normalize_text("  Hello World  ") == "hello world"

    def test_chinese(self) -> None:
        assert normalize_text("  工程伦理  ") == "工程伦理"

    def test_fullwidth(self) -> None:
        # NFKC normalizes fullwidth A to A
        assert normalize_text("Ａ") == "a"

    def test_collapse_whitespace(self) -> None:
        assert normalize_text("a   b\tc") == "a b c"


class TestExactMatchGrade:
    def test_choice_correct(self) -> None:
        score, is_correct = exact_match_grade("B", "B", 10)
        assert is_correct is True
        assert score == 10.0

    def test_choice_wrong(self) -> None:
        score, is_correct = exact_match_grade("A", "B", 10)
        assert is_correct is False
        assert score == 0.0

    def test_choice_case_insensitive(self) -> None:
        score, is_correct = exact_match_grade("c", "C", 5)
        assert is_correct is True
        assert score == 5.0

    def test_fill_correct(self) -> None:
        score, is_correct = exact_match_grade("工程伦理", "工程伦理", 5)
        assert is_correct is True

    def test_fill_wrong(self) -> None:
        score, is_correct = exact_match_grade("项目管理", "工程伦理", 5)
        assert is_correct is False

    def test_multi_choice_order(self) -> None:
        score, is_correct = exact_match_grade("ba", "AB", 10)
        assert is_correct is True


class TestKeywordExtract:
    def test_chinese(self) -> None:
        keywords = keyword_extract("工程伦理是工程师的核心素养，包括安全意识和社会责任。")
        assert len(keywords) >= 2
        assert "工程伦理是工程师的核心素养" in keywords or len(keywords) > 0

    def test_empty(self) -> None:
        assert keyword_extract("") == []

    def test_dedup(self) -> None:
        keywords = keyword_extract("工程伦理，工程伦理，安全")
        assert keywords.count("工程伦理") == 1


# ── Model tests ──────────────────────────────────────────────


class TestGradingModels:
    def test_question_grading_result(self) -> None:
        r = QuestionGradingResult(
            question_id="Q1", score=8, max_score=10, is_correct=True,
        )
        assert r.confidence == 1.0
        assert r.needs_review is False

    def test_grading_result_compute_stats(self) -> None:
        results = [
            QuestionGradingResult(question_id="Q1", score=10, max_score=10, is_correct=True),
            QuestionGradingResult(question_id="Q2", score=0, max_score=10, is_correct=False),
            QuestionGradingResult(
                question_id="Q3", score=7, max_score=10, is_correct=None,
                confidence=0.5, needs_review=True, grading_method="llm",
            ),
        ]
        gr = GradingResult(grading_id="G1", results=results)
        gr.compute_stats()
        assert gr.total_score == 17
        assert gr.max_total_score == 30
        assert gr.accuracy_rate == 0.5  # 1 correct out of 2 objective
        assert gr.needs_review_count == 1

    def test_grading_result_empty(self) -> None:
        gr = GradingResult(grading_id="G1")
        gr.compute_stats()
        assert gr.total_score == 0


# ── Parse JSON tests ─────────────────────────────────────────


class TestParseGradingJson:
    def test_valid(self) -> None:
        raw = json.dumps({
            "score": 8, "dimension_scores": {"coverage": 80, "logic": 70, "depth": 75, "expression": 85},
            "deduction_reasons": ["缺少案例"], "highlights": ["条理清晰"], "confidence": 0.85,
        })
        result = _parse_grading_json(raw)
        assert result is not None
        assert result["score"] == 8

    def test_markdown_fenced(self) -> None:
        inner = json.dumps({"score": 5, "confidence": 0.7})
        raw = f"```json\n{inner}\n```"
        result = _parse_grading_json(raw)
        assert result is not None

    def test_invalid(self) -> None:
        assert _parse_grading_json("不是JSON") is None


# ── grade_objective tests ────────────────────────────────────


class TestGradeObjective:
    def test_correct(self) -> None:
        r = grade_objective("Q1", "B", "B", 10)
        assert r.is_correct is True
        assert r.score == 10
        assert r.grading_method == "rule"

    def test_wrong(self) -> None:
        r = grade_objective("Q1", "A", "B", 10)
        assert r.is_correct is False
        assert r.score == 0


# ── grade_subjective tests ───────────────────────────────────


MOCK_LLM_GRADING_RESPONSE = json.dumps({
    "score": 12,
    "dimension_scores": {"coverage": 80, "logic": 75, "depth": 70, "expression": 85},
    "deduction_reasons": ["缺少对案例的深入分析"],
    "highlights": ["论述结构清晰"],
    "confidence": 0.82,
})


@pytest.mark.asyncio
async def test_grade_subjective_success() -> None:
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_GRADING_RESPONSE)

    r = await grade_subjective(
        "Q3", "简述工程伦理的意义", "工程师应该遵守伦理规范...",
        "工程伦理的意义在于...", 15, mock_llm,
    )
    assert r.score == 12
    assert r.dimension_scores is not None
    assert r.dimension_scores.coverage == 80
    assert r.confidence == 0.82
    assert r.needs_review is False
    assert r.grading_method == "llm"


@pytest.mark.asyncio
async def test_grade_subjective_empty_answer() -> None:
    mock_llm = AsyncMock()
    r = await grade_subjective("Q3", "题干", "", "标准答案", 10, mock_llm)
    assert r.score == 0
    assert "未作答" in r.deduction_reasons
    mock_llm.ainvoke.assert_not_called()


@pytest.mark.asyncio
async def test_grade_subjective_llm_failure() -> None:
    mock_llm = AsyncMock()
    mock_llm.ainvoke.side_effect = RuntimeError("timeout")

    r = await grade_subjective("Q3", "题干", "答案", "标准答案", 10, mock_llm)
    assert r.score == 0
    assert r.needs_review is True
    assert r.confidence == 0.0


@pytest.mark.asyncio
async def test_grade_subjective_bad_json() -> None:
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content="这不是JSON")

    r = await grade_subjective("Q3", "题干", "答案", "标准答案", 10, mock_llm)
    assert r.score == 0
    assert r.needs_review is True


@pytest.mark.asyncio
async def test_grade_subjective_low_confidence() -> None:
    low_conf_response = json.dumps({
        "score": 5, "dimension_scores": {"coverage": 40, "logic": 30, "depth": 20, "expression": 50},
        "deduction_reasons": ["内容不完整"], "highlights": [], "confidence": 0.3,
    })
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=low_conf_response)

    r = await grade_subjective("Q3", "题干", "答案", "标准答案", 10, mock_llm)
    assert r.confidence == 0.3
    assert r.needs_review is True


# ── grading_node tests ───────────────────────────────────────


@pytest.mark.asyncio
async def test_grading_node_mixed() -> None:
    """grading_node handles a mix of objective and subjective questions."""
    state = {
        "grading_input": [
            {"question_id": "Q1", "type": "choice", "stem": "选择题", "answer": "B", "score": 10, "student_answer": "B"},
            {"question_id": "Q2", "type": "fill", "stem": "填空题", "answer": "工程伦理", "score": 5, "student_answer": "项目管理"},
            {"question_id": "Q3", "type": "short_answer", "stem": "简述题", "answer": "标准答案", "score": 15, "student_answer": "学生答案"},
        ],
        "agent_outputs": [],
        "errors": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_GRADING_RESPONSE)

    with patch("src.agents.grading.get_llm", return_value=mock_llm):
        result = await grading_node(state)

    assert result["current_agent"] == "grading"
    gr = result["grading_result"]
    assert len(gr["results"]) == 3
    # Q1 correct, Q2 wrong, Q3 subjective
    assert gr["results"][0]["is_correct"] is True
    assert gr["results"][1]["is_correct"] is False
    assert gr["results"][2]["grading_method"] == "llm"
    assert result["agent_outputs"][0]["status"] == "success"


@pytest.mark.asyncio
async def test_grading_node_empty_input() -> None:
    """grading_node returns skipped when no grading_input."""
    state = {"grading_input": [], "agent_outputs": [], "errors": []}

    result = await grading_node(state)

    assert result["current_agent"] == "grading"
    assert result["agent_outputs"][0]["status"] == "skipped"
