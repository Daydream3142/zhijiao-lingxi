"""RAG tools: thin wrappers around retriever for use by Resource Agent."""

from __future__ import annotations

from typing import Any

from src.rag.retriever import (
    graph_recommend as _graph_recommend,
    semantic_search as _semantic_search,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def semantic_search(
    query: str,
    *,
    top_k: int = 20,
    course_id: str | None = None,
    chapter: str | None = None,
) -> list[dict[str, Any]]:
    """Semantic search over teaching resources in ChromaDB.

    Args:
        query: Natural-language query text.
        top_k: Maximum number of results.
        course_id: Optional filter by course.
        chapter: Optional filter by chapter.

    Returns:
        List of result dicts with resource_id, text, score, metadata.
    """
    filters: dict[str, Any] | None = None
    if course_id or chapter:
        conditions = {}
        if course_id:
            conditions["course_id"] = course_id
        if chapter:
            conditions["chapter"] = chapter
        filters = conditions if len(conditions) == 1 else {"$and": [{k: v} for k, v in conditions.items()]}

    results = _semantic_search(query, top_k=top_k, filters=filters)
    logger.info("semantic_search: query=%.30s top_k=%d → %d results", query, top_k, len(results))
    return results


async def graph_recommend(
    knowledge_point_ids: list[str],
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Graph-based resource recommendation via Neo4j.

    Args:
        knowledge_point_ids: Topic IDs to search along RELATED_RESOURCE edges.
        limit: Maximum number of results.

    Returns:
        List of result dicts with resource_id, score, metadata.
    """
    results = await _graph_recommend(knowledge_point_ids, limit=limit)
    logger.info("graph_recommend: %d topics → %d results", len(knowledge_point_ids), len(results))
    return results
