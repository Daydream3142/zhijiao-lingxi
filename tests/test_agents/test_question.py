"""Tests for the Question Agent (src/agents/question.py)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.question import (
    _build_config,
    _parse_questions_json,
    question_node,
    reflect_questions,
    validate_questions,
)
from src.models.question import (
    Difficulty,
    Question,
    QuestionSet,
    QuestionType,
)


# ── Model tests ──────────────────────────────────────────────


class TestQuestionModel:
    def test_question_creation(self) -> None:
        q = Question(
            question_id="Q001",
            type=QuestionType.CHOICE,
            difficulty=Difficulty.EASY,
            bloom_level="remember",
            knowledge_point_ids=["TP004"],
            stem="工程伦理的核心原则是？",
            options=["A. 利润最大化", "B. 公众安全", "C. 快速交付", "D. 成本控制"],
            answer="B",
            explanation="工程伦理的核心原则是保障公众安全。",
            score=5,
        )
        assert q.question_id == "Q001"
        assert q.type == QuestionType.CHOICE
        assert q.score == 5

    def test_question_set_compute_total_score(self) -> None:
        questions = [
            Question(question_id="Q1", type="choice", stem="t1", answer="A", score=10),
            Question(question_id="Q2", type="fill", stem="t2", answer="x", score=5),
            Question(question_id="Q3", type="short_answer", stem="t3", answer="y", score=15),
        ]
        qset = QuestionSet(question_set_id="QS001", questions=questions)
        total = qset.compute_total_score()
        assert total == 30
        assert qset.total_score == 30

    def test_question_set_compute_coverage(self) -> None:
        questions = [
            Question(question_id="Q1", type="choice", stem="t", answer="A",
                     knowledge_point_ids=["TP001", "TP002"]),
            Question(question_id="Q2", type="fill", stem="t", answer="x",
                     knowledge_point_ids=["TP003"]),
        ]
        qset = QuestionSet(question_set_id="QS001", questions=questions)
        rate = qset.compute_coverage(["TP001", "TP002", "TP003", "TP004"])
        assert rate == 0.75
        assert qset.coverage_rate == 0.75

    def test_question_set_coverage_empty_target(self) -> None:
        qset = QuestionSet(question_set_id="QS001", questions=[])
        rate = qset.compute_coverage([])
        assert rate == 1.0


# ── Parse tests ──────────────────────────────────────────────


class TestParseQuestionsJson:
    def test_parse_plain_array(self) -> None:
        raw = json.dumps([{"question_id": "Q1", "stem": "test"}])
        result = _parse_questions_json(raw)
        assert result is not None
        assert len(result) == 1

    def test_parse_markdown_fenced(self) -> None:
        raw = '```json\n[{"question_id": "Q1", "stem": "test"}]\n```'
        result = _parse_questions_json(raw)
        assert result is not None
        assert len(result) == 1

    def test_parse_dict_with_questions_key(self) -> None:
        raw = json.dumps({"questions": [{"question_id": "Q1", "stem": "test"}]})
        result = _parse_questions_json(raw)
        assert result is not None
        assert len(result) == 1

    def test_parse_invalid(self) -> None:
        result = _parse_questions_json("这不是JSON")
        assert result is None


# ── Validation tests ─────────────────────────────────────────


class TestValidateQuestions:
    def test_valid_questions(self) -> None:
        questions = [
            Question(question_id="Q1", type="choice", stem="题干",
                     options=["A", "B", "C", "D"], answer="A"),
            Question(question_id="Q2", type="fill", stem="题干", answer="答案"),
        ]
        warnings = validate_questions(questions)
        assert len(warnings) == 0

    def test_choice_missing_options(self) -> None:
        questions = [
            Question(question_id="Q1", type="choice", stem="题干",
                     options=["A"], answer="A"),
        ]
        warnings = validate_questions(questions)
        assert len(warnings) == 1
        assert "选项不足" in warnings[0]

    def test_empty_stem(self) -> None:
        questions = [
            Question(question_id="Q1", type="fill", stem="", answer="A"),
        ]
        warnings = validate_questions(questions)
        assert any("题干为空" in w for w in warnings)

    def test_empty_answer(self) -> None:
        questions = [
            Question(question_id="Q1", type="fill", stem="题干", answer=""),
        ]
        warnings = validate_questions(questions)
        assert any("答案为空" in w for w in warnings)


# ── Config builder test ──────────────────────────────────────


class TestBuildConfig:
    def test_default_config(self) -> None:
        state = {"agent_outputs": []}
        config = _build_config(state)
        assert config.question_count == 10

    def test_config_from_intent_params(self) -> None:
        state = {
            "agent_outputs": [
                {"agent": "orchestrator", "action": "identify_intent",
                 "params": {"question_count": 20}},
            ]
        }
        config = _build_config(state)
        assert config.question_count == 20


# ── Node integration tests (mocked LLM + Neo4j) ─────────────


MOCK_LLM_RESPONSE = json.dumps([
    {
        "question_id": "Q001",
        "type": "choice",
        "difficulty": "easy",
        "bloom_level": "remember",
        "knowledge_point_ids": ["TP004"],
        "stem": "工程伦理的核心要素不包括以下哪项？",
        "options": ["A. 公众安全", "B. 诚实守信", "C. 利润最大化", "D. 社会责任"],
        "answer": "C",
        "explanation": "利润最大化不是工程伦理的核心要素。",
        "score": 5,
        "source_chunk_ids": ["chunk_abc"],
    },
    {
        "question_id": "Q002",
        "type": "short_answer",
        "difficulty": "medium",
        "bloom_level": "understand",
        "knowledge_point_ids": ["TP005"],
        "stem": "简述工程师在项目中应如何处理利益冲突。",
        "options": [],
        "answer": "工程师应以公众利益为先，遵守行业规范，透明披露利益关系。",
        "explanation": "利益冲突处理是工程伦理的重要内容。",
        "score": 15,
        "source_chunk_ids": ["general_knowledge"],
    },
])

MOCK_KP_DETAILS = [
    {
        "topic_id": "TP004",
        "title": "工程伦理基础",
        "level": "核心",
        "difficulty": "中等",
        "keywords": ["伦理", "安全", "责任"],
        "core_competency": "职业素养",
        "prerequisite_titles": [],
    },
    {
        "topic_id": "TP005",
        "title": "利益冲突",
        "level": "进阶",
        "difficulty": "较难",
        "keywords": ["利益", "冲突", "披露"],
        "core_competency": "职业判断",
        "prerequisite_titles": ["工程伦理基础"],
    },
]


@pytest.mark.asyncio
async def test_question_node_success() -> None:
    """question_node generates questions when LLM returns valid JSON."""
    state = {
        "teaching_plan": {
            "chapter": "CH02",
            "topic": "工程伦理",
            "knowledge_points": ["TP004", "TP005"],
            "objectives": [{"description": "理解工程伦理基本原则", "bloom_level": "understand"}],
        },
        "user_message": "出一套工程伦理的测试题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_RESPONSE)

    async def _passthrough_reflect(questions, chunk_ids=None):
        return questions

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_knowledge_details", return_value=MOCK_KP_DETAILS),
        patch("src.agents.question.reflect_questions", side_effect=_passthrough_reflect),
    ):
        result = await question_node(state)

    assert result["current_agent"] == "question"
    assert result["question_set"] is not None
    qset = result["question_set"]
    assert len(qset["questions"]) == 2
    assert qset["total_score"] == 20
    assert qset["coverage_rate"] == 1.0  # both TP004 and TP005 covered
    assert result["agent_outputs"][0]["status"] == "success"


@pytest.mark.asyncio
async def test_question_node_no_teaching_plan() -> None:
    """question_node works even without a teaching_plan (direct generate_exam intent)."""
    state = {
        "teaching_plan": None,
        "user_message": "出一套关于团队协作的测试题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_RESPONSE)

    async def _passthrough_reflect(questions, chunk_ids=None):
        return questions

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.reflect_questions", side_effect=_passthrough_reflect),
    ):
        result = await question_node(state)

    assert result["current_agent"] == "question"
    assert result["question_set"] is not None
    assert len(result["question_set"]["questions"]) == 2


@pytest.mark.asyncio
async def test_question_node_llm_failure() -> None:
    """question_node handles LLM call failure gracefully."""
    state = {
        "teaching_plan": None,
        "user_message": "出题",
        "course_id": "",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.side_effect = RuntimeError("API timeout")

    with patch("src.agents.question.get_llm", return_value=mock_llm):
        result = await question_node(state)

    assert result["current_agent"] == "question"
    assert "errors" in result
    assert result["errors"][0]["agent"] == "question"


@pytest.mark.asyncio
async def test_question_node_bad_json() -> None:
    """question_node handles malformed LLM JSON output."""
    state = {
        "teaching_plan": None,
        "user_message": "出题",
        "course_id": "",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content="这不是JSON格式的内容")

    with patch("src.agents.question.get_llm", return_value=mock_llm):
        result = await question_node(state)

    assert result["current_agent"] == "question"
    assert "errors" in result
    assert "JSON 解析失败" in result["errors"][0]["error"]


# ── Source attribution tests ─────────────────────────────────


@pytest.mark.asyncio
async def test_question_node_fills_source_chunk_ids() -> None:
    """question_node should populate source_chunk_ids from LLM output."""
    state = {
        "teaching_plan": {
            "chapter": "CH02",
            "topic": "工程伦理",
            "knowledge_points": ["TP004", "TP005"],
            "objectives": [{"description": "理解工程伦理基本原则", "bloom_level": "understand"}],
        },
        "user_message": "出一套工程伦理的测试题",
        "course_id": "CRS001",
        "teacher_topics": ["工程伦理"],
        "matched_topic_ids": ["TP004"],
        "agent_outputs": [],
    }

    mock_chunks = [
        {"text": "工程伦理教材内容", "source": "textbook", "chunk_id": "chunk_abc"},
    ]

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_RESPONSE)

    async def _passthrough_reflect(questions, chunk_ids=None):
        return questions

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_knowledge_details", return_value=MOCK_KP_DETAILS),
        patch("src.agents.question.reflect_questions", side_effect=_passthrough_reflect),
        patch(
            "src.services.rag_service.retrieve_chunks_for_topics",
            new_callable=AsyncMock,
            return_value=mock_chunks,
        ),
    ):
        result = await question_node(state)

    qset = result["question_set"]
    q1 = qset["questions"][0]
    assert q1["source_chunk_ids"] == ["chunk_abc"]
    assert len(q1["source_chunks_text"]) == 1

    q2 = qset["questions"][1]
    assert q2["source_chunk_ids"] == ["general_knowledge"]


@pytest.mark.asyncio
async def test_reflect_questions_flags_invalid_source_ids() -> None:
    """reflect_questions should flag questions with non-existent chunk IDs."""
    questions = [
        Question(
            question_id="Q1", type="choice", stem="题干",
            options=["A", "B", "C", "D"], answer="A",
            source_chunk_ids=["chunk_valid", "chunk_invalid"],
        ),
        Question(
            question_id="Q2", type="fill", stem="题干", answer="答案",
            source_chunk_ids=["general_knowledge"],
        ),
    ]
    available = {"chunk_valid", "chunk_other"}

    # Mock the LLM reflection to pass all questions
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(
        content=json.dumps([
            {"question_id": "Q1", "passed": True, "issues": []},
            {"question_id": "Q2", "passed": True, "issues": []},
        ])
    )

    with patch("src.agents.question.get_llm", return_value=mock_llm):
        result = await reflect_questions(questions, available_chunk_ids=available)

    # Q1 should be flagged for invalid chunk_id
    assert result[0].needs_regeneration is True
    assert "chunk_invalid" in result[0].reflection_issues

    # Q2 with general_knowledge should be fine
    assert result[1].needs_regeneration is False


# ── Adaptive difficulty tests ────────────────────────────────


@pytest.mark.asyncio
async def test_question_node_adaptive_difficulty() -> None:
    """question_node should adjust difficulty distribution when analytics has weak points."""
    from src.agents.question import _adjust_difficulty_from_analytics
    from src.models.question import DifficultyDistribution

    state = {
        "teaching_plan": {
            "chapter": "CH02",
            "topic": "工程伦理",
            "knowledge_points": ["TP004", "TP005"],
            "objectives": [{"description": "理解工程伦理", "bloom_level": "understand"}],
        },
        "user_message": "出题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_analytics = {
        "weak_points": [
            {"topic_id": "TP004", "title": "工程伦理基础", "avg_score_rate": 0.3},
            {"topic_id": "TP005", "title": "利益冲突", "avg_score_rate": 0.4},
            {"topic_id": "TP006", "title": "职业责任", "avg_score_rate": 0.35},
        ],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_RESPONSE)

    async def _passthrough_reflect(questions, chunk_ids=None):
        return questions

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_knowledge_details", return_value=MOCK_KP_DETAILS),
        patch("src.agents.question.get_latest_analytics", new_callable=AsyncMock, return_value=mock_analytics),
        patch("src.agents.question.reflect_questions", side_effect=_passthrough_reflect),
    ):
        result = await question_node(state)

    assert result["question_set"] is not None
    # With 3 weak out of 5 total kp_ids (2 original + 3 weak, 2 overlap) -> weak_ratio > 0.5
    # Should have adjusted to easy-heavy distribution
    assert result["agent_outputs"][0]["status"] == "success"


def test_adjust_difficulty_high_weak_ratio() -> None:
    """High weak ratio should shift to easier distribution."""
    from src.agents.question import _adjust_difficulty_from_analytics
    from src.models.question import DifficultyDistribution

    dist = DifficultyDistribution(easy=0.3, medium=0.4, hard=0.3)
    adjusted = _adjust_difficulty_from_analytics(dist, 0.6)
    assert adjusted.easy == 0.5
    assert adjusted.hard == 0.1


def test_adjust_difficulty_zero_weak_ratio() -> None:
    """Zero weak ratio should shift to harder distribution."""
    from src.agents.question import _adjust_difficulty_from_analytics
    from src.models.question import DifficultyDistribution

    dist = DifficultyDistribution(easy=0.3, medium=0.4, hard=0.3)
    adjusted = _adjust_difficulty_from_analytics(dist, 0.0)
    assert adjusted.easy == 0.15
    assert adjusted.hard == 0.4


# ── Reflection in question_node tests ────────────────────────


@pytest.mark.asyncio
async def test_question_node_calls_reflect() -> None:
    """question_node should call reflect_questions when >= 2 questions generated."""
    state = {
        "teaching_plan": {
            "chapter": "CH02",
            "topic": "工程伦理",
            "knowledge_points": ["TP004", "TP005"],
            "objectives": [],
        },
        "user_message": "出题",
        "course_id": "CRS001",
        "agent_outputs": [],
    }

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=MOCK_LLM_RESPONSE)

    reflect_called = False

    async def _track_reflect(questions, chunk_ids=None):
        nonlocal reflect_called
        reflect_called = True
        return questions

    with (
        patch("src.agents.question.get_llm", return_value=mock_llm),
        patch("src.agents.question.get_knowledge_details", return_value=MOCK_KP_DETAILS),
        patch("src.agents.question.reflect_questions", side_effect=_track_reflect),
    ):
        result = await question_node(state)

    assert reflect_called
    assert result["question_set"] is not None
