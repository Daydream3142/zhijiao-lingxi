"""Unit tests for the Teaching Design Agent (Mock LLM + DB)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.teaching_design import (
    _parse_plan_json,
    _retrieve_similar_plans,
    _verify_source_attribution,
    teaching_design_node,
)

# ── Sample data ───────────────────────────────────────────────

SAMPLE_PLAN = {
    "title": "工程伦理基础",
    "chapter": "CH02",
    "topic": "伦理学基本概念与工程伦理原则",
    "objectives": [
        {"description": "理解伦理学基本概念", "bloom_level": "understand", "knowledge_point_ids": ["TP004"]},
        {"description": "掌握工程伦理核心原则", "bloom_level": "apply", "knowledge_point_ids": ["TP005"]},
    ],
    "knowledge_points": ["TP004", "TP005"],
    "key_concepts": ["伦理学", "工程伦理", "安全优先原则"],
    "activities": [
        {
            "title": "课堂导入",
            "description": "通过工程事故视频引入伦理讨论",
            "duration_minutes": 10,
            "method": "demo",
            "knowledge_point_ids": [],
            "teacher_actions": "播放视频并引导思考",
            "student_actions": "观看并思考",
        },
        {
            "title": "核心概念讲授",
            "description": "讲解伦理学基本概念",
            "duration_minutes": 30,
            "method": "lecture",
            "knowledge_point_ids": ["TP004"],
            "teacher_actions": "讲授核心概念",
            "student_actions": "记笔记、提问",
        },
        {
            "title": "案例讨论",
            "description": "分组讨论经典工程伦理案例",
            "duration_minutes": 25,
            "method": "discussion",
            "knowledge_point_ids": ["TP005"],
            "teacher_actions": "引导讨论",
            "student_actions": "分组讨论并发表观点",
        },
    ],
    "time_allocation": {
        "total_minutes": 90,
        "lecture_minutes": 40,
        "discussion_minutes": 30,
        "practice_minutes": 10,
        "assessment_minutes": 10,
    },
    "assessments": [
        {"method": "课堂提问", "description": "检查概念理解", "weight": 0.3},
    ],
    "homework": "阅读经典工程伦理案例并撰写简评",
    "reflection": "",
}

SYLLABUS = {
    "course_id": "CRS001",
    "course_name": "工程师职业素养（2025春）",
    "subject_name": "工程师职业素养",
    "credit": 3,
    "period": 48,
    "semester": "2025-Spring",
    "course_info": "",
}

TEACHER_DB = {
    "teacher_id": "TCH001",
    "teacher_name": "张明远",
    "description": "副教授",
    "teaching_style": "讨论式",
    "experience_years": 12,
    "expertise_areas": ["工程伦理", "职业规范"],
}


def _make_state(**overrides) -> dict:
    base = {
        "user_message": "帮我设计工程伦理基础这一章的教学方案",
        "session_id": "test-session",
        "course_id": "CRS001",
        "teacher_id": "TCH001",
        "teacher_profile": {"name": "张明远", "teaching_style": "讨论式"},
        "memory_context": "",
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }
    base.update(overrides)
    return base


def _mock_llm(content: str) -> AsyncMock:
    mock_resp = MagicMock()
    mock_resp.content = content
    llm = AsyncMock()
    llm.ainvoke.return_value = mock_resp
    return llm


# ── _parse_plan_json ──────────────────────────────────────────


def test_parse_plan_json_plain() -> None:
    """Should parse plain JSON string."""
    raw = json.dumps(SAMPLE_PLAN, ensure_ascii=False)
    result = _parse_plan_json(raw)
    assert result is not None
    assert result["title"] == "工程伦理基础"


def test_parse_plan_json_markdown_block() -> None:
    """Should parse JSON wrapped in markdown code fences."""
    raw = f"```json\n{json.dumps(SAMPLE_PLAN, ensure_ascii=False)}\n```"
    result = _parse_plan_json(raw)
    assert result is not None
    assert result["chapter"] == "CH02"


def test_parse_plan_json_bad_input() -> None:
    """Should return None for non-JSON input."""
    assert _parse_plan_json("这不是JSON") is None
    assert _parse_plan_json("") is None


# ── teaching_design_node: full generation ─────────────────────


@pytest.mark.asyncio
async def test_teaching_design_generates_plan() -> None:
    """Node should call LLM and return a teaching_plan dict."""
    llm = _mock_llm(json.dumps(SAMPLE_PLAN, ensure_ascii=False))

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123") as mock_draft,
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock, return_value="abc123") as mock_commit,
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(_make_state())

    assert result["teaching_plan"] is not None
    assert result["teaching_plan"]["title"] == "工程伦理基础"
    assert result["current_agent"] == "teaching_design"
    assert result["agent_outputs"][0]["status"] == "success"
    mock_draft.assert_called_once()
    mock_commit.assert_called_once()


@pytest.mark.asyncio
async def test_teaching_design_handles_parse_failure() -> None:
    """Node should return error when LLM output is not valid JSON."""
    llm = _mock_llm("这是一个自然语言回复，不是JSON")

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(_make_state())

    assert "errors" in result
    assert result["errors"][0]["agent"] == "teaching_design"
    assert "teaching_plan" not in result


@pytest.mark.asyncio
async def test_teaching_design_without_teacher_id() -> None:
    """Node should work even without teacher_id (skip commit)."""
    llm = _mock_llm(json.dumps(SAMPLE_PLAN, ensure_ascii=False))

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=None),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock) as mock_commit,
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(_make_state(teacher_id="", course_id=""))

    assert result["teaching_plan"] is not None
    mock_commit.assert_not_called()


# ── teaching_design_node: refine mode ─────────────────────────


@pytest.mark.asyncio
async def test_teaching_design_refine_mode() -> None:
    """When teaching_plan exists in state, node should use refine prompt."""
    refined_plan = {**SAMPLE_PLAN, "title": "工程伦理基础（修改版）"}
    llm = _mock_llm(json.dumps(refined_plan, ensure_ascii=False))

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
    ):
        result = await teaching_design_node(
            _make_state(
                user_message="把讨论时间增加到40分钟",
                teaching_plan=SAMPLE_PLAN,
            )
        )

    assert result["teaching_plan"]["title"] == "工程伦理基础（修改版）"

    # Verify refine prompt was used (LLM receives system message with "当前教案")
    call_args = llm.ainvoke.call_args[0][0]
    # Should be a list of messages where system contains "当前教案"
    system_text = call_args[0].content if hasattr(call_args[0], "content") else str(call_args[0])
    assert "当前教案" in system_text or "修改" in system_text


@pytest.mark.asyncio
async def test_teaching_design_prompt_uses_teacher_profile() -> None:
    """Full generation prompt should inject teacher profile data."""
    llm = _mock_llm(json.dumps(SAMPLE_PLAN, ensure_ascii=False))

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        await teaching_design_node(_make_state())

    # Verify the first LLM call (generation) was invoked with teacher info
    first_call_args = llm.ainvoke.call_args_list[0][0][0]
    system_msg = first_call_args[0].content if hasattr(first_call_args[0], "content") else str(first_call_args[0])
    assert "张明远" in system_msg
    assert "讨论式" in system_msg


# ── Source attribution verification ──────────────────────────


def test_verify_source_attribution_valid() -> None:
    """Chunk IDs that exist in available set should be marked verified=True."""
    plan = {
        "source_references": [
            {"chunk_id": "chunk_001", "text_excerpt": "工程伦理...", "used_in": "activity_1"},
            {"chunk_id": "general_knowledge", "text_excerpt": "", "used_in": "objective_1"},
        ]
    }
    available = {"chunk_001", "chunk_002"}
    _verify_source_attribution(plan, available)
    assert plan["source_references"][0]["verified"] is True
    assert plan["source_references"][1]["verified"] is True


def test_verify_source_attribution_invalid() -> None:
    """Chunk IDs not in available set should be marked verified=False."""
    plan = {
        "source_references": [
            {"chunk_id": "nonexistent_chunk", "text_excerpt": "...", "used_in": "activity_2"},
        ]
    }
    available = {"chunk_001", "chunk_002"}
    _verify_source_attribution(plan, available)
    assert plan["source_references"][0]["verified"] is False


@pytest.mark.asyncio
async def test_teaching_design_with_source_attribution() -> None:
    """When lecture context has RAG chunks, plan should include source_references."""
    plan_with_refs = {
        **SAMPLE_PLAN,
        "source_references": [
            {"chunk_id": "chunk_abc", "text_excerpt": "工程伦理...", "used_in": "activity_1"},
        ],
    }
    llm = _mock_llm(json.dumps(plan_with_refs, ensure_ascii=False))

    mock_chunks = [
        {"text": "工程伦理相关教材内容", "source": "textbook", "chunk_id": "chunk_abc"},
        {"text": "安全优先原则", "source": "textbook", "chunk_id": "chunk_def"},
    ]

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
        patch(
            "src.services.rag_service.retrieve_chunks_for_topics",
            new_callable=AsyncMock,
            return_value=mock_chunks,
        ),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(
            _make_state(
                lecture_title="工程伦理基础",
                teacher_topics=["工程伦理"],
                matched_topic_ids=["TP004"],
            )
        )

    plan = result["teaching_plan"]
    assert plan is not None
    assert len(plan.get("source_references", [])) == 1
    assert plan["source_references"][0]["verified"] is True


@pytest.mark.asyncio
async def test_teaching_design_fallback_rag_without_lecture_title() -> None:
    """When no lecture_title but user_message exists, fallback RAG should trigger source_references."""
    plan_with_refs = {
        **SAMPLE_PLAN,
        "source_references": [
            {"chunk_id": "chunk_fb1", "text_excerpt": "工程伦理...", "used_in": "activity_1"},
        ],
    }
    llm = _mock_llm(json.dumps(plan_with_refs, ensure_ascii=False))

    mock_chunks = [
        {"text": "工程伦理相关教材内容", "source": "textbook", "chunk_id": "chunk_fb1"},
        {"text": "职业道德基本原则", "source": "textbook", "chunk_id": "chunk_fb2"},
    ]

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
        patch(
            "src.services.rag_service.retrieve_chunks_for_topics",
            new_callable=AsyncMock,
            return_value=mock_chunks,
        ),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        # No lecture_title, no teacher_topics, no matched_topic_ids — just user_message
        result = await teaching_design_node(
            _make_state(
                user_message="帮我设计工程伦理基础这一章的教学方案",
            )
        )

    plan = result["teaching_plan"]
    assert plan is not None
    assert len(plan.get("source_references", [])) == 1
    assert plan["source_references"][0]["chunk_id"] == "chunk_fb1"
    assert plan["source_references"][0]["verified"] is True


# ── Few-shot injection tests ──────────────────────────────────


@pytest.mark.asyncio
async def test_teaching_design_few_shot_injection() -> None:
    """When ChromaDB returns similar plans, they should be injected into lecture_context."""
    llm = _mock_llm(json.dumps(SAMPLE_PLAN, ensure_ascii=False))

    mock_similar = [
        {"plan_id": "plan_old_1", "content": "历史教案内容1..."},
        {"plan_id": "plan_old_2", "content": "历史教案内容2..."},
    ]

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=mock_similar),
    ):
        result = await teaching_design_node(
            _make_state(lecture_title="工程伦理基础")
        )

    plan = result["teaching_plan"]
    assert plan is not None
    assert plan.get("_few_shot_injected") is True

    # Verify the prompt included the few-shot content
    call_args = llm.ainvoke.call_args_list[0][0][0]
    system_msg = call_args[0].content if hasattr(call_args[0], "content") else str(call_args[0])
    assert "历史优秀教案参考" in system_msg


# ── Tree-of-Thought variant tests ────────────────────────────


@pytest.mark.asyncio
async def test_teaching_design_tot_variants() -> None:
    """With class_hours >= 3 and no selected_variant, node should return plan_variants."""
    variants = [
        {"style": "案例分析", "title": "方案A", "activities": [{"title": "案例导入", "duration_minutes": 20}]},
        {"style": "翻转课堂", "title": "方案B", "activities": [{"title": "课前预习", "duration_minutes": 15}]},
        {"style": "实践项目", "title": "方案C", "activities": [{"title": "项目启动", "duration_minutes": 25}]},
    ]

    variant_llm = AsyncMock()
    variant_llm.ainvoke.return_value = MagicMock(
        content=json.dumps(variants, ensure_ascii=False),
    )

    with (
        patch("src.agents.teaching_design.get_llm", return_value=variant_llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(
            _make_state(
                lecture_title="工程伦理综合",
                class_hours=3,
            )
        )

    assert "plan_variants" in result
    assert len(result["plan_variants"]) == 3
    assert result["current_agent"] == "teaching_design"
    assert result["agent_outputs"][0]["action"] == "plan_variants"


@pytest.mark.asyncio
async def test_teaching_design_tot_selected() -> None:
    """With plan_variants + selected_variant, node should expand chosen variant into full plan."""
    variants = [
        {"style": "案例分析", "title": "方案A", "activities": [{"title": "案例导入", "duration_minutes": 20}]},
        {"style": "翻转课堂", "title": "方案B", "activities": [{"title": "课前预习", "duration_minutes": 15}]},
    ]

    llm = _mock_llm(json.dumps(SAMPLE_PLAN, ensure_ascii=False))

    with (
        patch("src.agents.teaching_design.get_llm", return_value=llm),
        patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=SYLLABUS),
        patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=TEACHER_DB),
        patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="abc123"),
        patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock),
        patch("src.agents.teaching_design._retrieve_similar_plans", new_callable=AsyncMock, return_value=[]),
    ):
        result = await teaching_design_node(
            _make_state(
                lecture_title="工程伦理综合",
                class_hours=3,
                plan_variants=variants,
                selected_variant=0,
            )
        )

    assert result["teaching_plan"] is not None
    assert result["teaching_plan"]["title"] == "工程伦理基础"

    # Verify the prompt included the chosen variant
    call_args = llm.ainvoke.call_args_list[0][0][0]
    system_msg = call_args[0].content if hasattr(call_args[0], "content") else str(call_args[0])
    assert "教师选择的教案方案" in system_msg


# ── Sub-graph load_memory_node dialogue loading ──────────────


@pytest.mark.asyncio
async def test_subgraph_load_memory_loads_dialogue() -> None:
    """Sub-graph load_memory_node should load dialogue history from memory_service."""
    mock_messages = [
        {"role": "user", "content": "设计教案"},
        {"role": "assistant", "content": "好的"},
    ]

    # Build the sub-graph and extract the load_memory_node function via its runnable
    from src.agents.teaching_design import build_teaching_design_graph

    with (
        patch("src.services.memory_service.load_teacher_profile", new_callable=AsyncMock, return_value=None),
        patch("src.services.memory_service.load_memory_context", new_callable=AsyncMock, return_value=""),
        patch("src.services.memory_service.load_dialogue_messages", new_callable=AsyncMock, return_value=mock_messages) as mock_load,
    ):
        g = build_teaching_design_graph(enable_reflection=False)
        # Access the raw async node function via .runnable.afunc
        load_memory_fn = g.nodes["load_memory"].runnable.afunc

        state = {
            "user_message": "设计教案",
            "teacher_id": "TCH001",
            "session_id": "sess-123",
            "agent_outputs": [],
            "errors": [],
        }
        result = await load_memory_fn(state)

    mock_load.assert_called_once_with("TCH001", "sess-123")
    assert result.get("messages") == mock_messages
