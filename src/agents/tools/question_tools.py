"""Question pipeline tool functions: RAG retrieval, similarity check, grounding score."""

from __future__ import annotations

import asyncio
from typing import Any

from src.db.chroma import QUESTION_BANK, TEACHING_RESOURCES, get_collection, get_embedding_fn
from src.db.mongodb import get_mongo_db
from src.rag.retriever import semantic_search
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def retrieve_knowledge_chunks(
    knowledge_point_name: str,
    description_hint: str = "",
    course_id: str = "",
    n_results: int = 5,
) -> list[dict[str, Any]]:
    """Retrieve relevant chunks from ChromaDB TEACHING_RESOURCES for RAG grounding.

    Args:
        knowledge_point_name: Name of the knowledge point.
        description_hint: Optional hint for search refinement.
        course_id: Optional course ID for filtering.
        n_results: Maximum number of results.

    Returns:
        List of dicts with keys: chunk_id, text, resource_title, resource_type, score.
    """
    query = f"{knowledge_point_name} {description_hint}".strip()
    if not query:
        return []

    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(
        None, lambda: semantic_search(query, top_k=n_results),
    )

    return [
        {
            "chunk_id": r["chunk_id"],
            "text": r.get("text", ""),
            "resource_title": r.get("metadata", {}).get("title", ""),
            "resource_type": r.get("metadata", {}).get("resource_type", ""),
            "score": r.get("score", 0.0),
        }
        for r in results
    ]


async def check_question_similarity(
    question_content: str,
    course_id: str = "",
    threshold: float = 0.85,
) -> dict[str, Any]:
    """Check question similarity against the QUESTION_BANK collection.

    Args:
        question_content: The question stem text.
        course_id: Optional course ID for scoped search.
        threshold: Similarity threshold for duplicate detection.

    Returns:
        Dict with keys: is_duplicate, similarity_score, similar_question_id.
    """
    default = {"is_duplicate": False, "similarity_score": 0.0, "similar_question_id": ""}

    try:
        collection = get_collection(QUESTION_BANK)
    except Exception:
        logger.debug("QUESTION_BANK collection not available")
        return default

    try:
        count = collection.count()
        if count == 0:
            return default
    except Exception:
        return default

    try:
        where = {"course_id": course_id} if course_id else None
        kwargs: dict[str, Any] = {
            "query_texts": [question_content],
            "n_results": 1,
        }
        if where:
            kwargs["where"] = where

        raw = collection.query(**kwargs)
    except Exception:
        logger.debug("QUESTION_BANK query failed", exc_info=True)
        return default

    if not raw or not raw.get("ids") or not raw["ids"][0]:
        return default

    distance = raw["distances"][0][0] if raw.get("distances") else 1.0
    similarity = max(0.0, 1.0 - distance)
    similar_id = raw["ids"][0][0]

    return {
        "is_duplicate": similarity >= threshold,
        "similarity_score": round(similarity, 4),
        "similar_question_id": similar_id if similarity >= threshold else "",
    }


async def compute_grounding_score(
    question_content: str,
    source_chunk_ids: list[str],
    course_id: str = "",
) -> float:
    """Compute grounding score via reverse retrieval hit rate.

    Uses question_content to search TEACHING_RESOURCES top 10, then
    checks how many of source_chunk_ids appear in the results.

    Args:
        question_content: The question stem text.
        source_chunk_ids: Expected source chunk IDs.
        course_id: Optional course ID.

    Returns:
        Hit rate as float (0.0-1.0). Returns 0.0 if source_chunk_ids is empty.
    """
    if not source_chunk_ids:
        return 0.0

    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(
        None, lambda: semantic_search(question_content, top_k=10),
    )

    if not results:
        return 0.0

    retrieved_ids = {r["chunk_id"] for r in results}
    hits = sum(1 for cid in source_chunk_ids if cid in retrieved_ids)
    return round(hits / len(source_chunk_ids), 4)


async def get_question_bank_stats(
    course_id: str,
    knowledge_point_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Aggregate question bank statistics from MongoDB.

    Args:
        course_id: Course ID to scope the query.
        knowledge_point_ids: Optional filter by knowledge point IDs.

    Returns:
        Dict with total_count, type_distribution, difficulty_distribution, kp_coverage.
    """
    db = get_mongo_db()
    match_filter: dict[str, Any] = {"course_id": course_id}
    if knowledge_point_ids:
        match_filter["question.knowledge_point_id"] = {"$in": knowledge_point_ids}

    pipeline: list[dict[str, Any]] = [
        {"$match": match_filter},
        {
            "$group": {
                "_id": None,
                "total_count": {"$sum": 1},
                "types": {"$push": "$question.type"},
                "difficulties": {"$push": "$question.difficulty"},
                "kp_ids": {"$addToSet": "$question.knowledge_point_id"},
                "avg_quality": {"$avg": "$quality_score"},
            }
        },
    ]

    cursor = db["question_bank"].aggregate(pipeline)
    results = await cursor.to_list(length=1)

    if not results:
        return {
            "total": 0,
            "by_type": {},
            "difficulty_distribution": {},
            "kp_coverage": [],
            "avg_quality": 0.0,
        }

    stats = results[0]
    type_dist: dict[str, int] = {}
    for t in stats.get("types", []):
        type_dist[t] = type_dist.get(t, 0) + 1
    diff_dist: dict[str, int] = {}
    for d in stats.get("difficulties", []):
        diff_dist[d] = diff_dist.get(d, 0) + 1

    return {
        "total": stats.get("total_count", 0),
        "by_type": type_dist,
        "difficulty_distribution": diff_dist,
        "kp_coverage": stats.get("kp_ids", []),
        "avg_quality": round(stats.get("avg_quality", 0.0), 4),
    }
