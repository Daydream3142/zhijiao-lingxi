"""Integration test for GET /health endpoint."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient) -> None:
    """Health endpoint should return 200 with all databases ok."""
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["message"] == "healthy"
    data = body["data"]
    assert data["mysql"] == "ok"
    assert data["mongodb"] == "ok"
    assert data["neo4j"] == "ok"
    assert data["redis"] == "ok"
    assert data["chromadb"] == "ok"
