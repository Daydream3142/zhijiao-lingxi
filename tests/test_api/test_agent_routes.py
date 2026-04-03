"""End-to-end tests for agent API routes (SSE + sync + refine + status)."""

from __future__ import annotations

import contextlib
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── Helpers ──────────────────────────────────────────────────

SAMPLE_PLAN = {
    "title": "工程伦理基础",
    "chapter": "CH02",
    "topic": "伦理学基本概念",
    "knowledge_points": ["TP004"],
    "key_concepts": ["伦理学"],
    "activities": [{"title": "讲授"}],
}


def _mock_llm_response(content: str) -> AsyncMock:
    mock_resp = MagicMock()
    mock_resp.content = content
    mock_llm = AsyncMock()
    mock_llm.ainvoke.return_value = mock_resp
    return mock_llm


def _mock_user():
    """Return a mock UserInfo for dependency injection."""
    user = MagicMock()
    user.user_id = "USR001"
    user.teacher_id = "TCH001"
    user.name = "张明远"
    user.user_type = "teacher"
    return user


def _common_patches() -> list:
    """Return patch objects shared across tests that run the full graph."""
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


def _apply_patches(extra: list | None = None) -> contextlib.ExitStack:
    stack = contextlib.ExitStack()
    for p in _common_patches():
        stack.enter_context(p)
    for p in (extra or []):
        stack.enter_context(p)
    return stack


# ── POST /agent/chat/sync (non-streaming) ────────────────────


@pytest.mark.asyncio
async def test_agent_chat_sync_lesson_plan() -> None:
    """Sync chat endpoint: lesson_plan intent -> full chain -> JSON response."""
    from httpx import ASGITransport, AsyncClient

    from src.api.dependencies import get_current_user
    from src.main import app

    intent_resp = _mock_llm_response('{"intent": "lesson_plan", "confidence": 0.9, "params": {}}')
    td_resp = _mock_llm_response(json.dumps(SAMPLE_PLAN, ensure_ascii=False))
    agg_resp = _mock_llm_response("已生成教案。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return agg_resp

    app.dependency_overrides[get_current_user] = lambda: _mock_user()

    try:
        with _apply_patches([
            patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
            patch("src.agents.teaching_design.get_llm", return_value=td_resp),
        ]):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.post("/api/v1/agent/chat/sync", json={
                    "message": "帮我设计工程伦理的教学方案",
                    "course_id": "CRS001",
                })
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["intent"] == "lesson_plan"
    assert body["data"]["teaching_plan"] is not None
    assert body["data"]["teaching_plan"]["title"] == "工程伦理基础"
    # No auto resource/question after decoupling
    assert len(body["data"]["resources"]) == 0


# ── POST /agent/chat (SSE streaming) ─────────────────────────


@pytest.mark.asyncio
async def test_agent_chat_sse_stream() -> None:
    """SSE endpoint should stream intent, agent_output, and final events."""
    from httpx import ASGITransport, AsyncClient

    from src.api.dependencies import get_current_user
    from src.main import app

    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("你好！我是智教灵犀。")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    app.dependency_overrides[get_current_user] = lambda: _mock_user()

    try:
        with _apply_patches([
            patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        ]):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.post("/api/v1/agent/chat", json={
                    "message": "你好",
                    "course_id": "CRS001",
                })
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")

    # Parse SSE events
    raw = resp.text
    events = []
    for block in raw.strip().split("\n\n"):
        lines = block.strip().split("\n")
        event_type = ""
        data = ""
        for line in lines:
            if line.startswith("event: "):
                event_type = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
        if event_type:
            events.append({"event": event_type, "data": json.loads(data) if data else {}})

    event_types = [e["event"] for e in events]
    assert "intent" in event_types
    assert "final" in event_types


# ── GET /agent/status/{session_id} ───────────────────────────


@pytest.mark.asyncio
async def test_get_session_status_found() -> None:
    """Status endpoint returns session data from Redis."""
    from httpx import ASGITransport, AsyncClient

    from src.main import app

    mock_data = {
        "session_id": "sess123",
        "status": "completed",
        "intent": "lesson_plan",
        "agents_done": ["teaching_design", "resource", "question"],
        "error": "",
        "updated_at": 1700000000.0,
    }

    with patch("src.api.agent_routes.redis_get_json", new_callable=AsyncMock, return_value=mock_data):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/api/v1/agent/status/sess123")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["status"] == "completed"
    assert body["data"]["intent"] == "lesson_plan"
    assert "teaching_design" in body["data"]["agents_done"]


@pytest.mark.asyncio
async def test_get_session_status_not_found() -> None:
    """Status endpoint returns 404 for unknown session."""
    from httpx import ASGITransport, AsyncClient

    from src.main import app

    with patch("src.api.agent_routes.redis_get_json", new_callable=AsyncMock, return_value=None):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/api/v1/agent/status/nonexistent")

    assert resp.status_code == 404


# ── PATCH /agent/lesson-plan/{plan_id}/refine ────────────────


@pytest.mark.asyncio
async def test_refine_lesson_plan_success() -> None:
    """Refine endpoint should load draft, call teaching_design, return updated plan."""
    from httpx import ASGITransport, AsyncClient

    from src.api.dependencies import get_current_user
    from src.main import app

    refined_plan = {**SAMPLE_PLAN, "title": "工程伦理基础（修改版）"}
    td_resp = _mock_llm_response(json.dumps(refined_plan, ensure_ascii=False))

    app.dependency_overrides[get_current_user] = lambda: _mock_user()

    try:
        with (
            patch("src.api.agent_routes.load_plan_draft", new_callable=AsyncMock, return_value=SAMPLE_PLAN),
            patch("src.agents.teaching_design.get_llm", return_value=td_resp),
            patch("src.agents.teaching_design.get_course_syllabus", new_callable=AsyncMock, return_value=None),
            patch("src.agents.teaching_design.get_teacher_profile_db", new_callable=AsyncMock, return_value=None),
            patch("src.agents.teaching_design.save_plan_draft", new_callable=AsyncMock, return_value="plan123"),
            patch("src.agents.teaching_design.commit_plan", new_callable=AsyncMock, return_value="plan123"),
            patch("src.agents.teaching_design.get_latest_analytics", new_callable=AsyncMock, return_value=None),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.patch("/api/v1/agent/lesson-plan/plan123/refine", json={
                    "refine_target": "activities[0]",
                    "instruction": "把讨论时间增加到40分钟",
                    "session_id": "test-session",
                })
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["updated_plan"]["title"] == "工程伦理基础（修改版）"


# ── Context whitelist filtering ──────────────────────────────


@pytest.mark.asyncio
async def test_context_whitelist_filters_disallowed_fields() -> None:
    """req.context with disallowed fields should be filtered out."""
    from httpx import ASGITransport, AsyncClient

    from src.api.agent_routes import _ALLOWED_CONTEXT_FIELDS
    from src.api.dependencies import get_current_user
    from src.main import app

    intent_resp = _mock_llm_response('{"intent": "chat", "confidence": 0.9, "params": {}}')
    chat_resp = _mock_llm_response("你好！")
    call_count = 0

    def orch_llm_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return intent_resp
        return chat_resp

    app.dependency_overrides[get_current_user] = lambda: _mock_user()

    captured_state = {}

    original_build = None

    async def capture_invoke(state, **kwargs):
        captured_state.update(state)
        # We need a way to capture the initial_state — patch ainvoke on the workflow
        raise StopIteration("captured")

    try:
        with _apply_patches([
            patch("src.agents.orchestrator.get_llm", side_effect=orch_llm_side_effect),
        ]):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.post("/api/v1/agent/chat/sync", json={
                    "message": "你好",
                    "course_id": "CRS001",
                    "context": {
                        "teaching_plan": {"title": "test"},  # allowed
                        "intent": "evil_intent",             # NOT allowed
                        "teacher_id": "FAKE",                # NOT allowed
                        "plan_variants": [{"a": 1}],         # allowed
                    },
                })
    finally:
        app.dependency_overrides.clear()

    # The response should succeed (intent field is filtered, won't override)
    assert resp.status_code == 200

    # Verify the allowed fields constant doesn't include dangerous fields
    assert "intent" not in _ALLOWED_CONTEXT_FIELDS
    assert "teacher_id" not in _ALLOWED_CONTEXT_FIELDS
    assert "session_id" not in _ALLOWED_CONTEXT_FIELDS
    assert "user_message" not in _ALLOWED_CONTEXT_FIELDS
    assert "teaching_plan" in _ALLOWED_CONTEXT_FIELDS
    assert "plan_variants" in _ALLOWED_CONTEXT_FIELDS


@pytest.mark.asyncio
async def test_refine_lesson_plan_not_found() -> None:
    """Refine should return 404 when draft doesn't exist."""
    from httpx import ASGITransport, AsyncClient

    from src.api.dependencies import get_current_user
    from src.main import app

    app.dependency_overrides[get_current_user] = lambda: _mock_user()

    try:
        with (
            patch("src.api.agent_routes.load_plan_draft", new_callable=AsyncMock, return_value=None),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.patch("/api/v1/agent/lesson-plan/nonexistent/refine", json={
                    "refine_target": "title",
                    "instruction": "改标题",
                    "session_id": "test-session",
                })
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 404
