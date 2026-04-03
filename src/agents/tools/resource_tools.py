"""Resource Agent tools: local retrieval, web search, and reranking.

Eight @tool functions for the ReAct Resource Agent:
- Local: semantic_search, graph_recommend, get_resource_detail, get_resource_text_content
- Web: web_search_academic, web_search_video, web_search_general
- Utility: rerank_results
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.tools import tool

from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)


# ── 域名常量（单一定义权，MCP server 引用此处） ──────────────────

VIDEO_DOMAINS: list[str] = [
    "bilibili.com",
    "icourse163.org",
    "open.163.com",
    "study.163.com",
    "xuetangx.com",
    "mooc.cn",
    "zhihuishu.com",
    "ke.qq.com",
    "youtube.com",
    "coursera.org",
]

ACADEMIC_DOMAINS: list[str] = [
    "cnki.net",
    "xuetangx.com",
    "icourse163.org",
    "edu.cn",
]

AUDIO_DOMAINS: list[str] = ["ximalaya.com", "qtfm.cn", "lizhi.fm"]

_VIDEO_URL_PATTERNS: list[str] = VIDEO_DOMAINS + ["b23.tv", "youtu.be"]


def _parse_tool_input(tool_input: str | dict) -> dict | str:
    """Parse ReAct tool_input from JSON string to dict. Returns error string on failure."""
    if isinstance(tool_input, dict):
        return tool_input
    try:
        parsed = json.loads(tool_input)
        if isinstance(parsed, dict):
            return parsed
        return json.dumps([{"error": f"Expected JSON object, got {type(parsed).__name__}"}], ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        return json.dumps([{"error": f"Invalid JSON: {str(tool_input)[:100]}"}], ensure_ascii=False)


def _is_video_url(url: str) -> bool:
    """Check if a URL belongs to a known video platform.

    Args:
        url: The URL string to check.

    Returns:
        True if the URL matches a known video platform domain.
    """
    if not url:
        return False
    url_lower = url.lower()
    return any(domain in url_lower for domain in _VIDEO_URL_PATTERNS)


# ── Local retrieval tools ────────────────────────────────────────


@tool
def semantic_search(tool_input: str) -> str:
    """Search local teaching resources by semantic similarity.

    输入 JSON: {"query": "搜索词", "course_id": "", "n_results": 10, "resource_type": "", "excluded_ids": ""}
    - query(必填): Natural-language search query.
    - course_id: Optional course ID filter.
    - n_results: Max results to return (default 10).
    - resource_type: Optional type filter (video, document, ppt, image, audio).
    - excluded_ids: Comma-separated resource IDs to exclude (already recommended).
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    query: str = params.get("query", "")
    if not query:
        return json.dumps([{"error": "缺少必填参数 query"}], ensure_ascii=False)
    course_id: str = params.get("course_id", "")
    n_results: int = int(params.get("n_results", 10))
    resource_type: str = params.get("resource_type", "")
    excluded_ids: str = params.get("excluded_ids", "")
    try:
        from src.rag.retriever import semantic_search as _sem_search, _legacy_weighted_merge as _merge_results

        # Strip type keywords from query to avoid polluting semantic embedding
        if resource_type:
            from src.agents.resource import RESOURCE_TYPE_KEYWORDS

            clean_query = query
            for kw in RESOURCE_TYPE_KEYWORDS.get(resource_type, []):
                clean_query = re.sub(re.escape(kw), "", clean_query, flags=re.IGNORECASE)
            clean_query = re.sub(r"[的\s]{2,}", " ", clean_query).strip().strip("的 ")
            if len(clean_query) >= 2:
                query = clean_query

        conditions: list[dict[str, Any]] = []
        if course_id:
            conditions.append({"course_id": course_id})
        if resource_type:
            conditions.append({"resource_type": resource_type})
        filters: dict[str, Any] | None = None
        if conditions:
            filters = conditions[0] if len(conditions) == 1 else {"$and": conditions}

        # Fetch extra when excluding to compensate for filtered-out results
        fetch_k = int(n_results * 2.5) if excluded_ids else n_results * 2
        raw = _sem_search(query, top_k=fetch_k, filters=filters)
        merged = _merge_results(raw, [])

        # Build exclusion set
        exclude_set: set[str] = set()
        if excluded_ids:
            exclude_set = {eid.strip() for eid in excluded_ids.split(",") if eid.strip()}

        results = []
        for item in merged:
            if len(results) >= n_results:
                break
            rid = item["resource_id"]
            if rid in exclude_set:
                continue
            meta = item.get("metadata", {})
            results.append({
                "resource_id": rid,
                "title": meta.get("title", ""),
                "score": round(item.get("score", 0.0), 3),
                "text": (item.get("text", "") or "")[:200],
                "resource_type": meta.get("resource_type", ""),
                "format": meta.get("format", ""),
                "origin": "local",
                "type_matched": not resource_type or meta.get("resource_type") == resource_type,
            })

        # If type-filtered results are too few, supplement without type filter
        if resource_type and len(results) < 3:
            fallback_filters: dict[str, Any] | None = None
            if course_id:
                fallback_filters = {"course_id": course_id}
            fallback_raw = _sem_search(query, top_k=n_results, filters=fallback_filters)
            fallback_merged = _merge_results(fallback_raw, [])
            existing_ids = {r["resource_id"] for r in results}
            for item in fallback_merged:
                if len(results) >= n_results:
                    break
                if item["resource_id"] in existing_ids:
                    continue
                existing_ids.add(item["resource_id"])
                meta = item.get("metadata", {})
                results.append({
                    "resource_id": item["resource_id"],
                    "title": meta.get("title", ""),
                    "score": round(item.get("score", 0.0), 3),
                    "text": (item.get("text", "") or "")[:200],
                    "resource_type": meta.get("resource_type", ""),
                    "format": meta.get("format", ""),
                    "origin": "local",
                    "type_matched": False,
                })

        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        logger.exception("semantic_search tool error")
        return json.dumps([{"error": f"语义搜索失败: {e}"}], ensure_ascii=False)


@tool
async def graph_recommend(tool_input: str) -> str:
    """Recommend resources linked to knowledge points via Neo4j knowledge graph.

    输入 JSON: {"topic_ids": ["TP004", "TP005"], "course_id": ""}
    - topic_ids(必填): List of topic IDs.
    - course_id: Optional course ID (unused currently, for future filtering).
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    topic_ids: list[str] = params.get("topic_ids", [])
    if not topic_ids or not isinstance(topic_ids, list):
        return json.dumps([{"error": "缺少必填参数 topic_ids (需为列表)"}], ensure_ascii=False)
    try:
        from src.rag.retriever import graph_recommend as _graph_rec

        raw = await _graph_rec(topic_ids, limit=20)
        results = []
        for item in raw:
            meta = item.get("metadata", {})
            results.append({
                "resource_id": item["resource_id"],
                "title": meta.get("title", ""),
                "score": round(item.get("score", 0.0), 3),
                "resource_type": meta.get("resource_type", ""),
                "format": meta.get("format", ""),
                "origin": "local",
            })
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        logger.exception("graph_recommend tool error")
        return json.dumps([{"error": f"知识图谱推荐失败: {e}"}], ensure_ascii=False)


@tool
async def get_resource_detail(resource_id: str) -> str:
    """Get detailed information about a specific resource from MongoDB.

    Args:
        resource_id: The resource ID to look up.

    Returns:
        JSON string of resource detail with title, type, format, file_path, source, etc.
    """
    try:
        from src.db.mongodb import get_mongo_db

        db = get_mongo_db()
        doc = await db["resource_contents"].find_one(
            {"resource_id": resource_id},
            {"_id": 0, "resource_id": 1, "title": 1, "resource_type": 1,
             "format": 1, "file_path": 1, "source": 1, "source_url": 1,
             "file_size": 1, "metadata": 1},
        )
        if doc:
            return json.dumps(dict(doc), ensure_ascii=False, default=str)
        return json.dumps({"error": f"未找到资源 {resource_id}"}, ensure_ascii=False)
    except Exception as e:
        logger.exception("get_resource_detail tool error")
        return json.dumps({"error": f"查询资源详情失败: {e}"}, ensure_ascii=False)


@tool
def get_resource_text_content(tool_input: str) -> str:
    """Get text chunks of a resource from ChromaDB.

    输入 JSON: {"resource_id": "RES001", "course_id": ""}
    - resource_id(必填): The resource ID to retrieve text for.
    - course_id: Optional course ID filter.
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    resource_id: str = params.get("resource_id", "")
    if not resource_id:
        return json.dumps([{"error": "缺少必填参数 resource_id"}], ensure_ascii=False)
    course_id: str = params.get("course_id", "")
    try:
        from src.db.chroma import TEACHING_RESOURCES, get_collection

        collection = get_collection(TEACHING_RESOURCES)
        where: dict[str, Any] = {"resource_id": resource_id}
        if course_id:
            where = {"$and": [{"resource_id": resource_id}, {"course_id": course_id}]}

        data = collection.get(where=where, include=["documents"])
        results = []
        for i, chunk_id in enumerate(data["ids"]):
            text = data["documents"][i] if data.get("documents") else ""
            results.append({"chunk_id": chunk_id, "text": (text or "")[:300]})
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        logger.exception("get_resource_text_content tool error")
        return json.dumps([{"error": f"获取资源文本失败: {e}"}], ensure_ascii=False)


# ── Web search tools ─────────────────────────────────────────────


def _tavily_search(
    query: str, max_results: int = 3, include_domains: list[str] | None = None,
    search_type: str = "",
) -> list[dict]:
    """Run a Tavily search synchronously. Returns simplified result list.

    Args:
        query: Search query string.
        max_results: Maximum number of results.
        include_domains: Optional domain whitelist.
        search_type: Resource type hint (e.g. "video") for type-aware fallback.
    """
    settings = get_settings()
    if not settings.tavily_api_key:
        return [{"info": "未配置搜索API（TAVILY_API_KEY），跳过网络搜索"}]

    try:
        from tavily import TavilyClient

        client = TavilyClient(api_key=settings.tavily_api_key)
        kwargs: dict[str, Any] = {
            "query": query,
            "max_results": max_results,
            "search_depth": "basic",
            "timeout": 15,
        }
        if include_domains:
            kwargs["include_domains"] = include_domains

        response = client.search(**kwargs)
        results = []
        for item in response.get("results", []):
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "content": (item.get("content", "") or "")[:300],
                "score": round(item.get("score", 0.5), 3),
                "source_url": item.get("url", ""),
                "origin": "web_search",
                "resource_type": "link",
            })

        # Domain-restricted search returned 0 results — retry without domain filter
        if not results and include_domains:
            logger.info(
                "Tavily domain-restricted search returned 0 for '%s', retrying without domain filter",
                query[:80],
            )
            kwargs.pop("include_domains", None)
            # 追加类型感知限定词，防止泛化搜索返回不相关结果
            original_query = kwargs["query"]
            if search_type == "video":
                suffix = "视频 教学资源"
            else:
                suffix = "高校教学课件"
            if "教学" not in original_query and "课程" not in original_query:
                kwargs["query"] = f"{original_query} {suffix}"
            response = client.search(**kwargs)
            for item in response.get("results", []):
                url = item.get("url", "")
                # 视频搜索 fallback: 仅对视频平台 URL 标记为 video
                if search_type == "video":
                    rtype = "video" if _is_video_url(url) else "link"
                else:
                    rtype = "link"
                results.append({
                    "title": item.get("title", ""),
                    "url": url,
                    "content": (item.get("content", "") or "")[:300],
                    "score": round(item.get("score", 0.5), 3),
                    "source_url": url,
                    "origin": "web_search",
                    "resource_type": rtype,
                })

        return results if results else [{"info": "网络搜索无结果"}]
    except Exception as e:
        logger.warning("Tavily search error for query '%s': %s", query[:80], e, exc_info=True)
        return [{"error": f"网络搜索失败: {e}"}]


@tool
def web_search_academic(tool_input: str) -> str:
    """Search academic and educational websites for teaching resources.

    输入 JSON: {"query": "搜索词", "max_results": 3, "resource_type": ""}
    - query(必填): Search query in Chinese or English.
    - max_results: Maximum number of results (default 3).
    - resource_type: Optional type hint (video, audio) to adjust search domains.
    Searches: cnki.net, xuetangx.com, icourse163.org, edu.cn domains.
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    query: str = params.get("query", "")
    if not query:
        return json.dumps([{"error": "缺少必填参数 query"}], ensure_ascii=False)
    max_results: int = int(params.get("max_results", 3))
    resource_type: str = params.get("resource_type", "")
    domains = list(ACADEMIC_DOMAINS)
    result_type = "link"
    search_type = ""
    if resource_type == "audio":
        domains = domains + AUDIO_DOMAINS
        result_type = "audio"
    elif resource_type == "video":
        domains = list(VIDEO_DOMAINS)
        result_type = "video"
        search_type = "video"
    results = _tavily_search(query, max_results=max_results, include_domains=domains, search_type=search_type)
    if result_type != "link":
        for r in results:
            if isinstance(r, dict) and not r.get("error") and not r.get("info"):
                r["resource_type"] = result_type
    return json.dumps(results, ensure_ascii=False)


@tool
def web_search_video(tool_input: str) -> str:
    """Search video platforms for teaching video resources.

    输入 JSON: {"query": "搜索词", "max_results": 3}
    - query(必填): Search query for video resources.
    - max_results: Maximum number of results (default 3).
    Searches: bilibili.com, icourse163.org, open.163.com domains.
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    query: str = params.get("query", "")
    if not query:
        return json.dumps([{"error": "缺少必填参数 query"}], ensure_ascii=False)
    max_results: int = int(params.get("max_results", 3))
    if "视频" not in query and "video" not in query.lower():
        query = f"{query} 视频 教学"
    results = _tavily_search(
        query, max_results=max_results, include_domains=VIDEO_DOMAINS,
        search_type="video",
    )
    for r in results:
        if isinstance(r, dict) and not r.get("error") and not r.get("info"):
            r["resource_type"] = "video" if _is_video_url(r.get("url", "")) else "link"
    return json.dumps(results, ensure_ascii=False)


@tool
def web_search_general(tool_input: str) -> str:
    """General web search for teaching resources (fallback when specific searches return nothing).

    输入 JSON: {"query": "搜索词", "max_results": 3}
    - query(必填): Search query.
    - max_results: Maximum number of results (default 3).
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    query: str = params.get("query", "")
    if not query:
        return json.dumps([{"error": "缺少必填参数 query"}], ensure_ascii=False)
    max_results: int = int(params.get("max_results", 3))
    return json.dumps(_tavily_search(query, max_results=max_results), ensure_ascii=False)


# ── Reranking tool ───────────────────────────────────────────────


@tool
def rerank_results(tool_input: str) -> str:
    """Rerank and deduplicate a mixed list of local and web resources.

    输入 JSON: {"resources_json": "[...]", "resource_type": ""}
    - resources_json(必填): JSON string of resource list to rerank.
    - resource_type: Optional type filter (video, document, ppt, image, audio).
    Local resources get a boost. Matching type gets additional boost.
    Deduplicates by resource_id and url.
    """
    params = _parse_tool_input(tool_input)
    if isinstance(params, str):
        return params
    resources_json = params.get("resources_json", "[]")
    resource_type: str = params.get("resource_type", "")

    try:
        resources = json.loads(resources_json) if isinstance(resources_json, str) else resources_json
    except (json.JSONDecodeError, TypeError):
        return json.dumps([{"error": "无法解析资源列表JSON"}], ensure_ascii=False)

    if not isinstance(resources, list):
        return json.dumps([{"error": "资源列表格式错误，需要数组"}], ensure_ascii=False)

    LOCAL_BOOST = 0.05
    TYPE_BOOST = 0.15
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[dict] = []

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

        # Boost local resources
        if r.get("origin") != "web_search":
            score += LOCAL_BOOST

        # Boost resources matching requested type
        is_type_matched = bool(resource_type and r.get("resource_type") == resource_type)
        if is_type_matched:
            score += TYPE_BOOST
        r["type_matched"] = is_type_matched or not resource_type

        r["score"] = min(round(score, 3), 1.0)
        unique.append(r)

    unique.sort(key=lambda x: x.get("score", 0.0), reverse=True)
    return json.dumps(unique, ensure_ascii=False)


# ── Tool list for Agent ──────────────────────────────────────────

RESOURCE_TOOLS = [
    semantic_search,
    graph_recommend,
    get_resource_detail,
    get_resource_text_content,
    web_search_academic,
    web_search_video,
    web_search_general,
    rerank_results,
]
