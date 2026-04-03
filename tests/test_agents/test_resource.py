"""Unit tests for the Resource Agent (ReAct architecture, Mock LLM + tools)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.resource import (
    _extract_query_context,
    _fallback_search,
    _score_resource_relevance,
    resource_node,
)

# ── Sample data ───────────────────────────────────────────────

SAMPLE_PLAN = {
    "title": "工程伦理基础",
    "chapter": "CH02",
    "topic": "伦理学基本概念与工程伦理原则",
    "knowledge_points": ["TP004", "TP005"],
    "key_concepts": ["伦理学", "工程伦理", "安全优先原则"],
    "activities": [{"title": "讲授"}],
}

SAMPLE_AGENT_RESOURCES = [
    {
        "resource_id": "RES001",
        "title": "工程伦理教材",
        "score": 0.85,
        "text": "工程伦理相关教材节选",
        "resource_type": "document",
        "format": "pdf",
        "origin": "local",
    },
    {
        "resource_id": "RES002",
        "title": "安全优先原则讲座视频",
        "score": 0.72,
        "text": "安全优先原则讲座视频",
        "resource_type": "video",
        "format": "mp4",
        "origin": "local",
    },
]


def _make_state(**overrides) -> dict:
    base = {
        "user_message": "帮我找一些工程伦理相关的资源",
        "session_id": "test-session",
        "course_id": "CRS001",
        "teacher_id": "TCH001",
        "teaching_plan": SAMPLE_PLAN,
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }
    base.update(overrides)
    return base


# ── _extract_query_context ───────────────────────────────────


def test_extract_query_context_from_plan() -> None:
    """Should extract topic, key_concepts, knowledge_points from plan."""
    state = _make_state()
    query, kps, course_id, chapter = _extract_query_context(state)

    assert "伦理学基本概念" in query
    assert "工程伦理" in query
    assert kps == ["TP004", "TP005"]
    assert course_id == "CRS001"
    assert chapter == "CH02"


def test_extract_query_context_no_plan() -> None:
    """Without teaching_plan, should use user_message as query."""
    state = _make_state(teaching_plan=None)
    query, kps, course_id, chapter = _extract_query_context(state)

    assert "资源" in query  # from user_message
    assert kps == []
    assert chapter == ""


def test_extract_query_context_with_matched_topic_ids() -> None:
    """matched_topic_ids should be merged into knowledge_points."""
    state = _make_state(matched_topic_ids=["TP010", "TP004"])
    query, kps, course_id, chapter = _extract_query_context(state)

    assert "TP010" in kps
    assert "TP004" in kps  # already in plan, not duplicated
    assert kps.count("TP004") == 1


# ── resource_node ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_resource_node_no_plan() -> None:
    """Without teaching_plan, should return skipped status."""
    result = await resource_node(_make_state(teaching_plan=None))

    assert result["current_agent"] == "resource"
    assert result["agent_outputs"][0]["status"] == "skipped"
    assert "resources" not in result


@pytest.mark.asyncio
async def test_resource_node_returns_resources() -> None:
    """Node should run ReAct agent and return resources."""
    with patch(
        "src.agents.resource._run_react_agent",
        new_callable=AsyncMock,
        return_value=SAMPLE_AGENT_RESOURCES,
    ), patch(
        "src.agents.resource._score_resource_relevance",
        new_callable=AsyncMock,
        side_effect=lambda q, r, **kw: r,
    ), patch(
        "src.agents.resource._enrich_from_mongodb",
        new_callable=AsyncMock,
    ), patch(
        "src.agents.resource.web_search_academic",
        new_callable=AsyncMock,
    ):
        result = await resource_node(_make_state())

    assert result["current_agent"] == "resource"
    assert result["agent_outputs"][0]["status"] == "success"
    assert len(result["resources"]) == 2
    assert result["resources"][0]["resource_id"] == "RES001"


@pytest.mark.asyncio
async def test_resource_node_fallback_on_timeout() -> None:
    """Should fallback to direct search on timeout."""
    import asyncio

    async def slow_agent(*args, **kwargs):
        await asyncio.sleep(200)
        return []

    fallback_resources = [{
        "resource_id": "FALLBACK001",
        "title": "降级结果",
        "relevance_score": 0.5,
        "description": "test",
        "resource_type": "document",
        "format": "pdf",
        "match_reason": "语义相关资源（降级检索）",
        "origin": "local",
    }]

    with patch(
        "src.agents.resource._run_react_agent",
        side_effect=slow_agent,
    ), patch(
        "src.agents.resource._fallback_search",
        new_callable=AsyncMock,
        return_value=fallback_resources,
    ), patch(
        "src.agents.resource._score_resource_relevance",
        new_callable=AsyncMock,
        side_effect=lambda q, r, **kw: r,
    ), patch(
        "src.agents.resource._enrich_from_mongodb",
        new_callable=AsyncMock,
    ), patch(
        "src.agents.resource.asyncio.wait_for",
        side_effect=asyncio.TimeoutError,
    ), patch(
        "src.agents.resource.web_search_academic",
        new_callable=AsyncMock,
    ):
        result = await resource_node(_make_state())

    assert result["current_agent"] == "resource"
    assert len(result["resources"]) == 1
    assert result["resources"][0]["resource_id"] == "FALLBACK001"


@pytest.mark.asyncio
async def test_resource_node_fallback_on_error() -> None:
    """Should fallback to direct search when ReAct agent crashes."""
    with patch(
        "src.agents.resource._run_react_agent",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Agent crashed"),
    ), patch(
        "src.agents.resource._fallback_search",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "src.agents.resource._score_resource_relevance",
        new_callable=AsyncMock,
        side_effect=lambda q, r, **kw: r,
    ), patch(
        "src.agents.resource._enrich_from_mongodb",
        new_callable=AsyncMock,
    ), patch(
        "src.agents.resource.web_search_academic",
        new_callable=AsyncMock,
    ):
        result = await resource_node(_make_state())

    assert result["current_agent"] == "resource"
    assert result["resources"] == []


@pytest.mark.asyncio
async def test_resource_node_empty_results() -> None:
    """Should handle empty results gracefully."""
    with patch(
        "src.agents.resource._run_react_agent",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "src.agents.resource._score_resource_relevance",
        new_callable=AsyncMock,
        side_effect=lambda q, r, **kw: r,
    ), patch(
        "src.agents.resource._enrich_from_mongodb",
        new_callable=AsyncMock,
    ), patch(
        "src.agents.resource.web_search_academic",
        new_callable=AsyncMock,
    ):
        result = await resource_node(_make_state())

    assert result["current_agent"] == "resource"
    assert result["agent_outputs"][0]["status"] == "success"
    assert result["resources"] == []


# ── Resource relevance scoring ───────────────────────────────


@pytest.mark.asyncio
async def test_score_resource_relevance_filters_low_score() -> None:
    """_score_resource_relevance should filter resources below threshold."""
    resources = [
        {"title": "工程伦理教材", "description": "工程伦理相关内容", "resource_id": "R1"},
        {"title": "烹饪技巧入门", "description": "如何做红烧肉", "resource_id": "R2"},
        {"title": "安全工程概论", "description": "安全工程基础知识", "resource_id": "R3"},
    ]

    llm_response = json.dumps([
        {"index": 0, "score": 0.9, "reason": "直接相关"},
        {"index": 1, "score": 0.1, "reason": "完全不相关"},
        {"index": 2, "score": 0.7, "reason": "部分相关"},
    ])

    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = MagicMock(content=llm_response)

    with patch("src.agents.resource.get_llm", return_value=mock_llm):
        result = await _score_resource_relevance("工程伦理", resources)

    # R2 (score=0.1) should be filtered out
    assert len(result) == 2
    assert result[0]["resource_id"] == "R1"
    assert result[0]["relevance_score"] == 0.9
    assert result[1]["resource_id"] == "R3"


@pytest.mark.asyncio
async def test_score_resource_relevance_empty_list() -> None:
    """_score_resource_relevance should handle empty list."""
    result = await _score_resource_relevance("query", [])
    assert result == []


# ── Search session integration ────────────────────────────────


@pytest.mark.asyncio
async def test_resource_node_loads_search_session() -> None:
    """resource_node should load search session and pass history to ReAct agent."""
    from src.models.resource import SearchSession

    mock_session = SearchSession(
        session_id="search-sess-1",
        teacher_id="TCH001",
        course_id="CRS001",
        turn_count=1,
        previous_queries=["上一次搜索"],
        excluded_resource_ids=["RES_OLD"],
        recommended_history=[{
            "query": "上一次搜索",
            "resource_ids": ["RES_OLD"],
            "web_resources": [],
            "resource_type": None,
        }],
        topic_focus="工程伦理",
    )

    captured_kwargs: dict = {}

    async def mock_react_agent(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return SAMPLE_AGENT_RESOURCES

    with patch(
        "src.agents.resource._run_react_agent",
        side_effect=mock_react_agent,
    ), patch(
        "src.services.search_session_service.get_session",
        new_callable=AsyncMock,
        return_value=mock_session,
    ), patch(
        "src.services.search_session_service.create_session",
        new_callable=AsyncMock,
        return_value=mock_session,
    ), patch(
        "src.services.search_session_service.update_session_after_search",
        new_callable=AsyncMock,
    ) as mock_update, patch(
        "src.agents.resource._score_resource_relevance",
        new_callable=AsyncMock,
        side_effect=lambda q, r, **kw: r,
    ), patch(
        "src.agents.resource._enrich_from_mongodb",
        new_callable=AsyncMock,
    ), patch(
        "src.agents.resource.web_search_academic",
        new_callable=AsyncMock,
    ):
        result = await resource_node(_make_state())

    # Verify search history was passed to ReAct agent
    assert captured_kwargs.get("turn_count") == "2"
    assert "RES_OLD" in (captured_kwargs.get("excluded_resource_ids") or [])
    assert captured_kwargs.get("topic_focus") == "工程伦理"

    # Verify search session was updated after search
    mock_update.assert_called_once()

    assert result["current_agent"] == "resource"
    assert len(result["resources"]) == 2


@pytest.mark.asyncio
async def test_score_resource_relevance_llm_failure() -> None:
    """_score_resource_relevance should return all resources on LLM failure."""
    resources = [{"title": "test", "resource_id": "R1"}]

    mock_llm = AsyncMock()
    mock_llm.ainvoke.side_effect = RuntimeError("LLM error")

    with patch("src.agents.resource.get_llm", return_value=mock_llm):
        result = await _score_resource_relevance("query", resources)

    assert len(result) == 1
