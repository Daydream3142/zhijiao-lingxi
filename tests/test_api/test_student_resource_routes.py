"""Tests for student stub routes and resource stub routes."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from src.api.dependencies import get_current_user
from src.main import app


# ── Helpers ──────────────────────────────────────────────────


def _mock_user():
    """Return a mock UserInfo for dependency injection."""
    user = MagicMock()
    user.user_id = "USR001"
    user.teacher_id = "TCH001"
    user.name = "张明远"
    user.user_type = "teacher"
    return user



# ═══════════════════════════════════════════════════════════════
# Student stub routes (no auth required)
# ═══════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_student_assignments() -> None:
    """GET /student/assignments/{student_id} returns 501 with mock data."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/api/v1/student/assignments/USR_S001")

    assert resp.status_code == 200  # HTTP 200, business code 501
    body = resp.json()
    assert body["code"] == 501
    assert body["message"] == "学生端接口尚未实现"
    assert isinstance(body["data"], list)
    assert len(body["data"]) >= 1
    assert "assignment_id" in body["data"][0]


@pytest.mark.asyncio
async def test_student_submit_assignment() -> None:
    """POST /student/submit/{assignment_id} returns 501 with confirmation."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post("/api/v1/student/submit/ASSIGN001?content=my+answer")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 501
    assert body["data"]["assignment_id"] == "ASSIGN001"
    assert body["data"]["status"] == "submitted"


@pytest.mark.asyncio
async def test_student_analytics() -> None:
    """GET /student/analytics/{student_id} returns 501 with mock analytics."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/api/v1/student/analytics/USR_S005?course_id=CRS001")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 501
    assert body["data"]["student_id"] == "USR_S005"
    assert body["data"]["course_id"] == "CRS001"
    assert "knowledge_mastery" in body["data"]
    assert "behavior_summary" in body["data"]


@pytest.mark.asyncio
async def test_student_learning_path() -> None:
    """GET /student/learning-path/{student_id} returns 501 with mock path."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/api/v1/student/learning-path/USR_S010")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 501
    assert body["data"]["student_id"] == "USR_S010"
    assert "recommended_path" in body["data"]
    assert len(body["data"]["recommended_path"]) >= 1


# ═══════════════════════════════════════════════════════════════
# Resource stub routes (auth required)
# ═══════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_resource_search() -> None:
    """GET /resources/search returns results from MongoDB."""
    mock_doc = {
        "resource_id": "RES001",
        "resource_type": "document",
        "metadata": {
            "title": "工程伦理概论",
            "description": "工程伦理基本概念",
            "course_id": "CRS001",
            "chapter": "CH02",
            "difficulty": "medium",
            "format": "pdf",
            "source": "出版社",
            "rating": 4.5,
            "usage_count": 0,
            "knowledge_points": [],
        },
    }

    mock_cursor = MagicMock()
    mock_cursor.limit = MagicMock(return_value=mock_cursor)
    mock_cursor.to_list = AsyncMock(return_value=[mock_doc])

    mock_collection = MagicMock()
    mock_collection.count_documents = AsyncMock(return_value=1)
    mock_collection.find = MagicMock(return_value=mock_cursor)

    mock_db = MagicMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_collection)

    app.dependency_overrides[get_current_user] = lambda: _mock_user()
    try:
        with patch("src.db.mongodb.get_mongo_db", return_value=mock_db):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                resp = await ac.get("/api/v1/resources/search?q=工程伦理&chapter=CH02&limit=5")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["query"] == "工程伦理"
    assert body["data"]["total"] == 1
    assert len(body["data"]["results"]) == 1
    assert body["data"]["results"][0]["resource_id"] == "RES001"


@pytest.mark.asyncio
async def test_resource_detail_not_found() -> None:
    """GET /resources/{resource_id} returns 404 when not found (real MongoDB query)."""
    from src.db.mongodb import close_mongodb, init_mongodb

    await init_mongodb()
    app.dependency_overrides[get_current_user] = lambda: _mock_user()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/api/v1/resources/RES_NONEXISTENT")
    finally:
        app.dependency_overrides.clear()
        await close_mongodb()

    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_resource_upload_requires_form_data() -> None:
    """POST /resources/upload returns 422 without required form fields."""
    app.dependency_overrides[get_current_user] = lambda: _mock_user()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post("/api/v1/resources/upload")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_resource_search_no_auth() -> None:
    """GET /resources/search without auth returns 403."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/api/v1/resources/search?q=test")

    assert resp.status_code == 403
