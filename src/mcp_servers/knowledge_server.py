"""MCP Server: Course knowledge graph query tools."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="zhijiao-knowledge",
    instructions="课程知识图谱查询工具：课程知识点、前置依赖、知识点关联资源",
    stateless_http=True,
)


@mcp.tool()
async def get_course_topics(course_id: str) -> str:
    """Get all knowledge topics for a course from the knowledge graph.

    Args:
        course_id: The course ID (e.g. "C001").

    Returns:
        JSON string of topic list with topic_id, name, chapter, difficulty.
    """
    from src.db.neo4j_client import execute_query

    cypher = """
    MATCH (c:Course {course_id: $course_id})-[:COVERS]->(t:Topic)
    RETURN t.topic_id AS topic_id,
           t.name AS name,
           t.chapter AS chapter,
           t.difficulty AS difficulty,
           t.description AS description
    ORDER BY t.chapter, t.topic_id
    """
    records = await execute_query(cypher, {"course_id": course_id})
    return json.dumps(records, ensure_ascii=False)


@mcp.tool()
async def get_prerequisites(topic_id: str, depth: int = 2) -> str:
    """Get prerequisite topics for a given topic from the knowledge graph.

    Traverses PREREQUISITE edges up to the specified depth.

    Args:
        topic_id: The topic ID (e.g. "TP004").
        depth: Max traversal depth (1-3, default 2).

    Returns:
        JSON string of prerequisite topic list with topic_id, name, level.
    """
    from src.db.neo4j_client import execute_query

    # Clamp depth to safe range
    depth = max(1, min(3, depth))

    # f-string for depth because Neo4j variable-length patterns don't support
    # parameterized upper bounds
    cypher = f"""
    MATCH path = (t:Topic {{topic_id: $topic_id}})-[:PREREQUISITE*1..{depth}]->(pre:Topic)
    RETURN DISTINCT pre.topic_id AS topic_id,
           pre.name AS name,
           pre.chapter AS chapter,
           length(path) AS level
    ORDER BY level, pre.topic_id
    """
    records = await execute_query(cypher, {"topic_id": topic_id})
    return json.dumps(records, ensure_ascii=False)


@mcp.tool()
async def get_topic_resources(topic_id: str, resource_type: str = "") -> str:
    """Get resources related to a specific knowledge topic.

    Args:
        topic_id: The topic ID (e.g. "TP004").
        resource_type: Optional filter by resource type (video, document, ppt, etc.).

    Returns:
        JSON string of resource list with resource_id, title, type, relevance_score.
    """
    from src.db.neo4j_client import execute_query

    # Base query
    cypher = """
    MATCH (t:Topic {topic_id: $topic_id})-[rel:RELATED_RESOURCE]->(r:Resource)
    """
    params: dict[str, Any] = {"topic_id": topic_id}

    # Optional type filter
    if resource_type:
        cypher += "WHERE r.type = $resource_type\n"
        params["resource_type"] = resource_type

    cypher += """
    RETURN r.resource_id AS resource_id,
           r.title AS title,
           r.type AS resource_type,
           r.format AS format,
           rel.relevance_score AS relevance_score,
           rel.usage_scenario AS usage_scenario
    ORDER BY rel.relevance_score DESC
    """
    records = await execute_query(cypher, params)
    return json.dumps(records, ensure_ascii=False)


@mcp.resource("knowledge://topics/{course_id}")
async def course_topics_resource(course_id: str) -> str:
    """LLM-friendly text summary of all topics for a course.

    Args:
        course_id: The course ID.

    Returns:
        Human-readable text listing all course topics.
    """
    from src.db.neo4j_client import execute_query

    cypher = """
    MATCH (c:Course {course_id: $course_id})-[:COVERS]->(t:Topic)
    RETURN t.topic_id AS topic_id,
           t.name AS name,
           t.chapter AS chapter,
           t.description AS description
    ORDER BY t.chapter, t.topic_id
    """
    records = await execute_query(cypher, {"course_id": course_id})

    if not records:
        return f"课程 {course_id} 未找到知识点。"

    lines = [f"课程 {course_id} 知识点列表（共 {len(records)} 个）：\n"]
    for r in records:
        chapter = r.get("chapter", "")
        tid = r.get("topic_id", "")
        name = r.get("name", "")
        desc = r.get("description", "")
        line = f"- [{tid}] {name}"
        if chapter:
            line += f"（{chapter}）"
        if desc:
            line += f": {desc}"
        lines.append(line)

    return "\n".join(lines)
