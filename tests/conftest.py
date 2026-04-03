"""Pytest fixtures for zhijiao-lingxi tests."""

from __future__ import annotations

from typing import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from src.db.chroma import close_chroma, init_chroma
from src.db.mongodb import close_mongodb, init_mongodb
from src.db.mysql import close_mysql, init_mysql
from src.db.neo4j_client import close_neo4j, init_neo4j
from src.db.redis_client import close_redis, init_redis
from src.main import app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Async HTTP test client with all databases initialised."""
    await init_mysql()
    await init_mongodb()
    await init_neo4j()
    init_chroma()
    await init_redis()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    await close_redis()
    close_chroma()
    await close_neo4j()
    await close_mongodb()
    await close_mysql()
