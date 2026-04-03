"""Health check endpoint — verifies all database connections."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from src.models.response import BaseResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=BaseResponse)
async def health_check() -> BaseResponse:
    """Check connectivity to all databases."""
    checks: dict[str, Any] = {}

    # MySQL
    try:
        from sqlalchemy import text

        from src.db.mysql import async_session_factory

        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
        checks["mysql"] = "ok"
    except Exception as e:
        checks["mysql"] = str(e)

    # MongoDB
    try:
        from src.db.mongodb import get_mongo_db

        db = get_mongo_db()
        await db.command("ping")
        checks["mongodb"] = "ok"
    except Exception as e:
        checks["mongodb"] = str(e)

    # Neo4j
    try:
        from src.db.neo4j_client import execute_query

        await execute_query("RETURN 1 AS n")
        checks["neo4j"] = "ok"
    except Exception as e:
        checks["neo4j"] = str(e)

    # Redis
    try:
        from src.db.redis_client import get_redis

        await get_redis().ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = str(e)

    # ChromaDB
    try:
        from src.db.chroma import get_chroma_client

        get_chroma_client().heartbeat()
        checks["chromadb"] = "ok"
    except Exception as e:
        checks["chromadb"] = str(e)

    all_ok = all(v == "ok" for v in checks.values())
    return BaseResponse(
        code=200 if all_ok else 503,
        message="healthy" if all_ok else "degraded",
        data=checks,
    )
