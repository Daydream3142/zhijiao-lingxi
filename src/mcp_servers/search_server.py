"""MCP Server: Teaching resource search tools (semantic search, graph recommend, rerank)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="zhijiao-search",
    instructions="教学资源检索工具集：语义搜索、知识图谱推荐、结果重排",
    stateless_http=True,
)


@mcp.tool()
def semantic_search(
    query: str,
    course_id: str = "",
    top_k: int = 10,
    resource_type: str = "",
) -> str:
    """Search local teaching resources by semantic similarity.

    Args:
        query: Natural-language search query.
        course_id: Optional course ID filter.
        top_k: Max results to return (default 10).
        resource_type: Optional type filter (video, document, ppt, image, audio).

    Returns:
        JSON string of resource list with resource_id, title, score, text snippet.
    """
    from src.rag.retriever import semantic_search as _sem_search
    from src.rag.retriever import _legacy_weighted_merge as _merge_results

    conditions: list[dict[str, Any]] = []
    if course_id:
        conditions.append({"course_id": course_id})
    if resource_type:
        conditions.append({"resource_type": resource_type})
    filters: dict[str, Any] | None = None
    if conditions:
        filters = conditions[0] if len(conditions) == 1 else {"$and": conditions}

    raw = _sem_search(query, top_k=top_k * 2, filters=filters)
    merged = _merge_results(raw, [])

    results = []
    for item in merged[:top_k]:
        meta = item.get("metadata", {})
        results.append({
            "resource_id": item["resource_id"],
            "title": meta.get("title", ""),
            "score": round(item.get("score", 0.0), 3),
            "text": (item.get("text", "") or "")[:200],
            "resource_type": meta.get("resource_type", ""),
            "format": meta.get("format", ""),
            "origin": "local",
        })

    return json.dumps(results, ensure_ascii=False)


@mcp.tool()
async def graph_recommend(topic_ids: list[str], top_k: int = 20) -> str:
    """Recommend resources linked to knowledge points via Neo4j knowledge graph.

    Args:
        topic_ids: List of topic IDs (e.g. ["TP004", "TP005"]).
        top_k: Max results to return (default 20).

    Returns:
        JSON string of resource list with resource_id, title, score.
    """
    from src.rag.retriever import graph_recommend as _graph_rec

    raw = await _graph_rec(topic_ids, limit=top_k)
    results = []
    for item in raw:
        meta = item.get("metadata", {})
        results.append({
            "resource_id": item["resource_id"],
            "title": meta.get("title", ""),
            "score": round(item.get("score", 0.0), 3),
            "resource_type": meta.get("resource_type", ""),
            "origin": "local",
        })

    return json.dumps(results, ensure_ascii=False)


@mcp.tool()
def rerank_results(resources_json: str, query: str = "", top_k: int = 10) -> str:
    """Rerank and deduplicate a mixed list of local and web resources.

    Local resources get a boost. Deduplicates by resource_id and url.

    Args:
        resources_json: JSON string of resource list to rerank.
        query: Original search query (unused currently, reserved for future reranker).
        top_k: Max results to return after reranking.

    Returns:
        JSON string of sorted, deduplicated resource list (best first).
    """
    try:
        resources = json.loads(resources_json) if isinstance(resources_json, str) else resources_json
    except (json.JSONDecodeError, TypeError):
        return json.dumps([{"error": "无法解析资源列表JSON"}], ensure_ascii=False)

    if not isinstance(resources, list):
        return json.dumps([{"error": "资源列表格式错误，需要数组"}], ensure_ascii=False)

    LOCAL_BOOST = 0.05
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[dict[str, Any]] = []

    for r in resources:
        if not isinstance(r, dict) or r.get("error") or r.get("info"):
            continue

        rid = r.get("resource_id", "")
        url = r.get("url", "") or r.get("source_url", "")

        if rid and rid in seen_ids:
            continue
        if url and url in seen_urls:
            continue

        if rid:
            seen_ids.add(rid)
        if url:
            seen_urls.add(url)

        score = r.get("score", 0.0)
        if r.get("origin") != "web_search":
            score += LOCAL_BOOST

        r["score"] = min(round(score, 3), 1.0)
        unique.append(r)

    unique.sort(key=lambda x: x.get("score", 0.0), reverse=True)
    return json.dumps(unique[:top_k], ensure_ascii=False)
