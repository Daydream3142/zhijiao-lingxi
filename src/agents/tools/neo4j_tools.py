"""Neo4j knowledge-graph query tools for Agents."""

from __future__ import annotations

from typing import Any

from src.db.neo4j_client import execute_query
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def get_knowledge_details(
    knowledge_point_ids: list[str],
) -> list[dict[str, Any]]:
    """Fetch detailed info for knowledge points from Neo4j.

    Args:
        knowledge_point_ids: Topic IDs (e.g. ["TP004", "TP005"]).

    Returns:
        List of dicts with topic_id, title, level, difficulty, keywords,
        core_competency, and related prerequisite titles.
    """
    if not knowledge_point_ids:
        return []

    cypher = """
    UNWIND $topic_ids AS tid
    MATCH (t:Topic {topic_id: tid})
    OPTIONAL MATCH (t)-[:PREREQUISITE]->(prereq:Topic)
    RETURN t.topic_id AS topic_id,
           t.title AS title,
           t.level AS level,
           t.difficulty AS difficulty,
           t.keywords AS keywords,
           t.core_competency AS core_competency,
           collect(DISTINCT prereq.title) AS prerequisite_titles
    """
    records = await execute_query(cypher, {"topic_ids": knowledge_point_ids})

    results: list[dict[str, Any]] = []
    for rec in records:
        results.append({
            "topic_id": rec["topic_id"],
            "title": rec.get("title", ""),
            "level": rec.get("level", ""),
            "difficulty": rec.get("difficulty", ""),
            "keywords": rec.get("keywords", []),
            "core_competency": rec.get("core_competency", ""),
            "prerequisite_titles": rec.get("prerequisite_titles", []),
        })

    logger.info("get_knowledge_details: %d requested → %d found",
                len(knowledge_point_ids), len(results))
    return results


async def get_prerequisite_resources(
    knowledge_point_ids: list[str],
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Get resources linked to *prerequisite* knowledge points.

    Traverses ``(Topic)-[:PREREQUISITE]->(PrereqTopic)-[:RELATED_RESOURCE]->(Resource)``
    to find resources for prerequisite topics.

    Args:
        knowledge_point_ids: Current topic IDs.
        limit: Maximum results.

    Returns:
        List of dicts with resource_id, prereq_topic_id, score, metadata.
    """
    if not knowledge_point_ids:
        return []

    cypher = """
    UNWIND $topic_ids AS tid
    MATCH (t:Topic {topic_id: tid})-[:PREREQUISITE]->(prereq:Topic)-[rel:RELATED_RESOURCE]->(r:Resource)
    WHERE NOT prereq.topic_id IN $topic_ids
    RETURN DISTINCT r.resource_id AS resource_id,
           prereq.topic_id AS prereq_topic_id,
           prereq.title AS prereq_title,
           r.type AS resource_type,
           r.format AS format,
           rel.relevance_score AS relevance_score
    ORDER BY relevance_score DESC
    LIMIT $limit
    """
    records = await execute_query(cypher, {
        "topic_ids": knowledge_point_ids,
        "limit": limit,
    })

    results: list[dict[str, Any]] = []
    for rec in records:
        raw_score = rec.get("relevance_score", 0) or 0
        results.append({
            "resource_id": rec["resource_id"],
            "prereq_topic_id": rec.get("prereq_topic_id", ""),
            "prereq_title": rec.get("prereq_title", ""),
            "score": min(raw_score / 100.0, 1.0),
            "metadata": {
                "resource_type": rec.get("resource_type", ""),
                "format": rec.get("format", ""),
            },
            "source": "prerequisite",
        })

    logger.info("get_prerequisite_resources: %d topics → %d results",
                len(knowledge_point_ids), len(results))
    return results
