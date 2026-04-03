"""Tests for exam routes, analytics routes, and resource models.

All external dependencies (LLM, databases, auth) are mocked.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from src.api.dependencies import get_current_user
from src.main import app
from src.models.resource import (
    Difficulty,
    ResourceMetadata,
    ResourceRecommendation,
    ResourceSearchQuery,
    ResourceType,
)


# ── Helpers ──────────────────────────────────────────────────────


def _mock_user() -> MagicMock:
    user = MagicMock()
    user.user_id = "USR001"
    user.teacher_id = "TCH001"
    user.name = "张明远"
    user.user_type = "teacher"
    return user


@pytest_asyncio.fixture
async def client():
    """Async HTTP client with auth dependency overridden."""
    app.dependency_overrides[get_current_user] = lambda: _mock_user()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ── Exam: POST /api/v1/exam/generate ────────────────────────────


@pytest.mark.asyncio
async def test_generate_questions_success(client: AsyncClient) -> None:
    """question_node returns a question_set -> 200 with data."""
    mock_result = {"question_set": {"id": "QS001", "questions": []}}
    with patch(
        "src.api.exam_routes.question_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.post(
            "/api/v1/exam/generate",
            params={"topic": "工程伦理", "question_count": 5},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["question_set"]["id"] == "QS001"
    assert "questions" in body["data"]["question_set"]


@pytest.mark.asyncio
async def test_generate_questions_failure(client: AsyncClient) -> None:
    """question_node returns errors -> response code 500."""
    mock_result = {"errors": [{"error": "出题失败"}]}
    with patch(
        "src.api.exam_routes.question_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.post("/api/v1/exam/generate")

    assert resp.status_code == 200  # HTTP status is 200; business code is 500
    body = resp.json()
    assert body["code"] == 500
    assert "出题失败" in body["message"]


@pytest.mark.asyncio
async def test_generate_questions_empty_errors(client: AsyncClient) -> None:
    """question_node returns empty result (no question_set, no errors) -> fallback message."""
    with patch(
        "src.api.exam_routes.question_node",
        new_callable=AsyncMock,
        return_value={},
    ):
        resp = await client.post("/api/v1/exam/generate")

    body = resp.json()
    assert body["code"] == 500
    assert body["message"] == "出题失败"


# ── Exam: POST /api/v1/exam/grade ───────────────────────────────


def _grade_request_body() -> dict:
    return {
        "question_set_id": "QS001",
        "student_id": "USR_S001",
        "items": [
            {
                "question_id": "Q1",
                "type": "choice",
                "student_answer": "A",
                "answer": "A",
                "score": 10,
                "stem": "题目",
            }
        ],
    }


@pytest.mark.asyncio
async def test_grade_answers_success(client: AsyncClient) -> None:
    """grading_node returns grading_result -> 200 with merged ids."""
    mock_result = {"grading_result": {"total_score": 85}}
    with patch(
        "src.api.exam_routes.grading_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.post("/api/v1/exam/grade", json=_grade_request_body())

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["total_score"] == 85
    assert body["data"]["question_set_id"] == "QS001"
    assert body["data"]["student_id"] == "USR_S001"


@pytest.mark.asyncio
async def test_grade_answers_failure(client: AsyncClient) -> None:
    """grading_node returns errors -> response code 500."""
    mock_result = {"errors": [{"error": "批改失败"}]}
    with patch(
        "src.api.exam_routes.grading_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.post("/api/v1/exam/grade", json=_grade_request_body())

    body = resp.json()
    assert body["code"] == 500
    assert "批改失败" in body["message"]


@pytest.mark.asyncio
async def test_grade_answers_empty_result(client: AsyncClient) -> None:
    """grading_node returns empty dict -> fallback error message."""
    with patch(
        "src.api.exam_routes.grading_node",
        new_callable=AsyncMock,
        return_value={},
    ):
        resp = await client.post("/api/v1/exam/grade", json=_grade_request_body())

    body = resp.json()
    assert body["code"] == 500
    assert body["message"] == "批改失败"


# ── Analytics: GET /api/v1/analytics/class/{class_id} ────────────


@pytest.mark.asyncio
async def test_class_analytics_success(client: AsyncClient) -> None:
    """analytics_node returns analytics_report -> 200 with class_id injected."""
    mock_result = {"analytics_report": {"summary": "report"}}
    with patch(
        "src.api.analytics_routes.analytics_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.get("/api/v1/analytics/class/CLS001")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["summary"] == "report"
    assert body["data"]["class_id"] == "CLS001"


@pytest.mark.asyncio
async def test_class_analytics_failure(client: AsyncClient) -> None:
    """analytics_node returns agent_outputs with failure -> response code 500."""
    mock_result = {"agent_outputs": [{"output": "分析失败"}]}
    with patch(
        "src.api.analytics_routes.analytics_node",
        new_callable=AsyncMock,
        return_value=mock_result,
    ):
        resp = await client.get("/api/v1/analytics/class/CLS001")

    body = resp.json()
    assert body["code"] == 500
    assert "分析失败" in body["message"]


@pytest.mark.asyncio
async def test_class_analytics_empty_result(client: AsyncClient) -> None:
    """analytics_node returns empty dict -> fallback error message."""
    with patch(
        "src.api.analytics_routes.analytics_node",
        new_callable=AsyncMock,
        return_value={},
    ):
        resp = await client.get("/api/v1/analytics/class/CLS001")

    body = resp.json()
    assert body["code"] == 500
    assert body["message"] == "学情分析失败"


# ── Resource models ──────────────────────────────────────────────


class TestResourceType:
    """Validate ResourceType enum members."""

    def test_enum_values(self) -> None:
        assert ResourceType.TEXT.value == "text"
        assert ResourceType.IMAGE.value == "image"
        assert ResourceType.VIDEO.value == "video"
        assert ResourceType.AUDIO.value == "audio"
        assert ResourceType.PPT.value == "ppt"
        assert ResourceType.DOCUMENT.value == "document"


class TestDifficulty:
    """Validate Difficulty enum members."""

    def test_enum_values(self) -> None:
        assert Difficulty.EASY.value == "easy"
        assert Difficulty.MEDIUM.value == "medium"
        assert Difficulty.HARD.value == "hard"


class TestResourceRecommendation:
    """Validate ResourceRecommendation instantiation and defaults."""

    def test_create_with_valid_data(self) -> None:
        rec = ResourceRecommendation(
            resource_id="RES001",
            title="工程伦理导论",
            resource_type=ResourceType.DOCUMENT,
            relevance_score=0.85,
            match_reason="高度匹配",
        )
        assert rec.resource_id == "RES001"
        assert rec.title == "工程伦理导论"
        assert rec.resource_type == ResourceType.DOCUMENT
        assert rec.relevance_score == 0.85
        assert rec.match_reason == "高度匹配"
        # defaults
        assert rec.description == ""
        assert rec.difficulty == Difficulty.MEDIUM
        assert rec.knowledge_points == []
        assert rec.rating == 0.0


class TestResourceMetadata:
    """Validate ResourceMetadata fields including Optional ones."""

    def test_create_full(self) -> None:
        now = datetime(2025, 9, 1, 12, 0, 0)
        meta = ResourceMetadata(
            resource_id="RES002",
            resource_type=ResourceType.VIDEO,
            title="职业素养案例讲解",
            file_path="/data/videos/case1.mp4",
            description="案例视频",
            course_id="CRS001",
            chapter="第三章",
            knowledge_points=["KP01", "KP02"],
            difficulty=Difficulty.HARD,
            format="mp4",
            source="自建",
            upload_time=now,
            usage_count=42,
            rating=4.5,
        )
        assert meta.resource_id == "RES002"
        assert meta.resource_type == ResourceType.VIDEO
        assert meta.upload_time == now
        assert meta.usage_count == 42
        assert meta.knowledge_points == ["KP01", "KP02"]

    def test_optional_defaults(self) -> None:
        meta = ResourceMetadata(
            resource_id="RES003",
            resource_type=ResourceType.TEXT,
            title="简单文本",
        )
        assert meta.upload_time is None
        assert meta.usage_count == 0
        assert meta.description == ""


class TestResourceSearchQuery:
    """Validate ResourceSearchQuery defaults and limit validation."""

    def test_defaults(self) -> None:
        query = ResourceSearchQuery()
        assert query.q == ""
        assert query.resource_type is None
        assert query.course_id is None
        assert query.chapter is None
        assert query.difficulty is None
        assert query.limit == 10

    def test_limit_within_bounds(self) -> None:
        query = ResourceSearchQuery(limit=50)
        assert query.limit == 50

        query = ResourceSearchQuery(limit=1)
        assert query.limit == 1

    def test_limit_too_high(self) -> None:
        with pytest.raises(ValidationError):
            ResourceSearchQuery(limit=51)

    def test_limit_too_low(self) -> None:
        with pytest.raises(ValidationError):
            ResourceSearchQuery(limit=0)
