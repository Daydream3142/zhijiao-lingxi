"""MCP Server: Web search tools for teaching resources."""

from __future__ import annotations

import asyncio
import json

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="zhijiao-websearch",
    instructions="网络搜索工具集：学术资源搜索、视频搜索、通用搜索",
    stateless_http=True,
)


@mcp.tool()
async def web_search_academic(query: str, max_results: int = 5) -> str:
    """Search academic and educational websites for teaching resources.

    Searches: cnki.net, xuetangx.com, icourse163.org, edu.cn domains.

    Args:
        query: Search query in Chinese or English.
        max_results: Maximum number of results (default 5).

    Returns:
        JSON string of web resource list with title, url, content snippet, score.
    """
    from src.agents.tools.resource_tools import ACADEMIC_DOMAINS, _tavily_search

    results = await asyncio.to_thread(
        _tavily_search, query, max_results, list(ACADEMIC_DOMAINS),
    )
    return json.dumps(results, ensure_ascii=False)


@mcp.tool()
async def web_search_video(query: str, max_results: int = 5) -> str:
    """Search video platforms for teaching video resources.

    Searches: bilibili.com, icourse163.org, open.163.com domains.
    Automatically prepends "视频 教学" to the query.

    Args:
        query: Search query for video resources.
        max_results: Maximum number of results (default 5).

    Returns:
        JSON string of video resource list with title, url, content snippet, score.
    """
    from src.agents.tools.resource_tools import VIDEO_DOMAINS, _is_video_url, _tavily_search

    if "视频" not in query and "video" not in query.lower():
        query = f"视频 教学 {query}"
    results = await asyncio.to_thread(
        _tavily_search, query, max_results, list(VIDEO_DOMAINS), "video",
    )
    for r in results:
        if isinstance(r, dict) and not r.get("error") and not r.get("info"):
            r["resource_type"] = "video" if _is_video_url(r.get("url", "")) else "link"
    return json.dumps(results, ensure_ascii=False)


@mcp.tool()
async def web_search_general(query: str, max_results: int = 5) -> str:
    """General web search for teaching resources.

    No domain restrictions. Use as fallback when specific searches return nothing.

    Args:
        query: Search query.
        max_results: Maximum number of results (default 5).

    Returns:
        JSON string of web resource list with title, url, content snippet, score.
    """
    from src.agents.tools.resource_tools import _tavily_search

    results = await asyncio.to_thread(
        _tavily_search, query, max_results,
    )
    return json.dumps(results, ensure_ascii=False)
