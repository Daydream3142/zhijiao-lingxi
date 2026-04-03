"""Shared RAG content retrieval for lecture-based context injection."""

from __future__ import annotations

from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_chroma_results(
    results: dict[str, Any],
    source: str,
    seen: set[str],
) -> list[dict[str, Any]]:
    """Parse ChromaDB query results into chunk dicts, skipping duplicates."""
    chunks: list[dict[str, Any]] = []
    if not results or not results.get("documents") or not results["documents"][0]:
        return chunks
    docs = results["documents"][0]
    ids = results["ids"][0] if results.get("ids") else [""] * len(docs)
    for doc, rid in zip(docs, ids):
        key = f"{rid}_{doc[:50]}"
        if key in seen:
            continue
        seen.add(key)
        chunks.append({"text": doc[:500], "source": source, "chunk_id": rid})
    return chunks


async def retrieve_chunks_for_topics(
    teacher_topics: list[str],
    matched_topic_ids: list[str],
    course_id: str,
    max_chunks: int = 15,
) -> list[dict[str, Any]]:
    """Retrieve relevant chunks from ChromaDB for lecture context.

    Three retrieval routes:
    1. Semantic search in teaching_resources using teacher topic text (per-topic).
    2. Use matched KG topic descriptions to search teaching_resources.
    3. Expand via Neo4j relationships to find related topics, then search teaching_resources.

    Args:
        teacher_topics: Teacher-defined topic descriptions.
        matched_topic_ids: KG topic IDs matched from outline.
        course_id: Course ID for scoping.
        max_chunks: Maximum number of chunks to return.

    Returns:
        List of chunk dicts, each containing text, source, and chunk_id.
    """
    from src.db.chroma import KNOWLEDGE_TOPICS, TEACHING_RESOURCES, get_collection

    all_chunks: list[dict[str, Any]] = []
    seen: set[str] = set()
    where_filter = {"course_id": course_id} if course_id else None

    # === Route 1: Per-topic semantic search in teaching_resources ===
    if teacher_topics:
        try:
            collection = get_collection(TEACHING_RESOURCES)
            for topic_text in teacher_topics[:5]:
                if not topic_text.strip():
                    continue
                results = collection.query(
                    query_texts=[topic_text],
                    n_results=3,
                    where=where_filter,
                )
                all_chunks.extend(_parse_chroma_results(results, "textbook", seen))
        except Exception:
            logger.debug("Route 1: teaching resources query failed")

    # === Route 2: Matched KG topic descriptions → search teaching_resources ===
    if matched_topic_ids:
        try:
            topic_collection = get_collection(KNOWLEDGE_TOPICS)
            resource_collection = get_collection(TEACHING_RESOURCES)
            for tid in matched_topic_ids[:5]:
                topic_result = topic_collection.get(ids=[tid], include=["documents"])
                if topic_result and topic_result["documents"] and topic_result["documents"][0]:
                    topic_desc = topic_result["documents"][0]
                    results = resource_collection.query(
                        query_texts=[topic_desc],
                        n_results=2,
                        where=where_filter,
                    )
                    all_chunks.extend(_parse_chroma_results(results, "kg_topic", seen))
        except Exception:
            logger.debug("Route 2: KG topic → resource query failed")

    # === Route 3: Neo4j relationship expansion → search teaching_resources ===
    if matched_topic_ids:
        try:
            from src.db.neo4j_client import execute_query

            related_records = await execute_query(
                """
                MATCH (t:Topic)-[:PREREQUISITE|KNOWLEDGE_LINK|EXTENDS|CONTRASTS]-(related:Topic)
                WHERE t.topic_id IN $tids
                  AND NOT related.topic_id IN $tids
                RETURN DISTINCT related.topic_id AS tid, related.title AS title
                LIMIT 10
                """,
                {"tids": matched_topic_ids[:5]},
            )
            if related_records:
                resource_collection = get_collection(TEACHING_RESOURCES)
                for record in related_records:
                    title = record.get("title", "")
                    if not title:
                        continue
                    results = resource_collection.query(
                        query_texts=[title],
                        n_results=2,
                        where=where_filter,
                    )
                    all_chunks.extend(_parse_chroma_results(results, "kg_related", seen))
        except Exception:
            logger.debug("Route 3: Neo4j expansion query failed", exc_info=True)

    return all_chunks[:max_chunks]


async def retrieve_content_for_topics(
    teacher_topics: list[str],
    matched_topic_ids: list[str],
    course_id: str,
    max_chunks: int = 15,
) -> str:
    """Retrieve relevant content from ChromaDB for lecture context (backward-compatible).

    Args:
        teacher_topics: Teacher-defined topic descriptions.
        matched_topic_ids: KG topic IDs matched from outline.
        course_id: Course ID for scoping.
        max_chunks: Maximum number of chunks to return.

    Returns:
        Formatted text combining retrieved content.
    """
    chunks = await retrieve_chunks_for_topics(
        teacher_topics, matched_topic_ids, course_id, max_chunks,
    )
    if not chunks:
        return ""
    return "\n\n---\n\n".join(c["text"] for c in chunks)
