"""Resource Agent: ReAct-based teaching resource retrieval and recommendation."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.llm import get_llm, get_resource_llm
from src.agents.state import AgentState
from src.agents.tools.resource_tools import (
    RESOURCE_TOOLS,
    _is_video_url,
    semantic_search,
    web_search_academic,
    web_search_general,
    web_search_video,
)
from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────────
_WEB_FALLBACK_MIN_SCORE = 0.4

# ── MCP Tool Caller ──────────────────────────────────────────────


class MCPToolCaller:
    """Lightweight MCP client for calling tools on a local MCP server."""

    def __init__(self, server_url: str) -> None:
        self._server_url = server_url

    async def discover(self) -> list[dict[str, Any]]:
        """Discover available tools from the MCP server.

        Returns:
            List of tool descriptors with name, description, inputSchema.
        """
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with streamable_http_client(self._server_url) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                result = await session.list_tools()
                return [
                    {
                        "name": t.name,
                        "description": t.description or "",
                        "inputSchema": t.inputSchema if hasattr(t, "inputSchema") else {},
                    }
                    for t in result.tools
                ]

    async def call(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool on the MCP server.

        Args:
            tool_name: Name of the tool to invoke.
            arguments: Tool arguments as a dict.

        Returns:
            Parsed tool result (text content).
        """
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with streamable_http_client(self._server_url) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                # Extract text from content blocks
                texts = [c.text for c in result.content if hasattr(c, "text")]
                return texts[0] if len(texts) == 1 else "\n".join(texts)

# ── Resource type keyword mapping ────────────────────────────────

RESOURCE_TYPE_KEYWORDS: dict[str, list[str]] = {
    "video": ["视频", "录像", "录播", "微课", "慕课", "MOOC", "video", "公开课视频"],
    "document": ["文档", "文献", "论文", "资料", "教材", "讲义", "阅读材料", "document", "PDF"],
    "ppt": ["PPT", "课件", "幻灯片", "演示文稿", "slides", "ppt"],
    "image": ["图片", "图解", "图表", "信息图", "示意图", "image", "插图"],
    "audio": ["音频", "播客", "录音", "podcast", "audio"],
}


def extract_requested_type(query: str) -> str | None:
    """Extract requested resource type from user query via keyword matching.

    Args:
        query: User's natural-language query.

    Returns:
        Resource type string or None if no specific type requested.

    Note:
        当前仅支持提取单一资源类型（取 query 中最早出现的关键词匹配）。
        若用户同时指定多种类型（如"帮我找视频和课件"），只会返回最早匹配的一种。
        后续可扩展为返回 list[str] 支持多类型。
    """
    query_lower = query.lower()
    best_type: str | None = None
    best_pos = len(query) + 1
    for rtype, keywords in RESOURCE_TYPE_KEYWORDS.items():
        for kw in keywords:
            pos = query_lower.find(kw.lower())
            if pos != -1 and pos < best_pos:
                best_pos = pos
                best_type = rtype
    return best_type


# ── ReAct prompt ─────────────────────────────────────────────────

RESOURCE_AGENT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", (
        "你是教学资源推荐专家。根据教师需求，综合使用本地资源库和网络搜索推荐最相关的教学资源。\n\n"
        "可用工具:\n{tools}\n\n"
        "工具名称列表: {tool_names}\n\n"
        "推荐策略:\n"
        "1. 始终先用 semantic_search 搜本地资源\n"
        "2. 有 matched_topic_ids 时用 graph_recommend 补充\n"
        "3. 无论本地是否充足，都必须调用至少一个网络搜索工具\n"
        "4. 工具失败时换另一个，不重复调用失败的工具\n"
        "5. 收集够资源后，用 rerank_results 排序去重\n\n"
        "## 资源类型约束规则（必须遵守）\n\n"
        "用户期望的资源类型: {requested_resource_type}\n\n"
        "当 requested_resource_type 不为空时，你必须严格遵守以下规则：\n"
        "1. 工具调用策略：\n"
        "   - video → 必须首先调用 web_search_video，然后调用 semantic_search(resource_type=\"video\") 补充本地视频\n"
        "   - document → 优先调用 semantic_search(resource_type=\"document\")，本地教材库命中率高\n"
        "   - ppt → 优先调用 semantic_search(resource_type=\"ppt\")，本地课件库命中率高\n"
        "   - image → 调用 semantic_search(resource_type=\"image\") + web_search_general(query 加\"图片/图解\")\n"
        "   - audio → 调用 web_search_general(query 加\"音频/播客\")为主，本地音频资源较少\n"
        "2. 调用 rerank_results 时，必须传入 resource_type=\"{requested_resource_type}\"，启用类型过滤。\n"
        "3. 最终推荐列表中，匹配 requested_resource_type 的资源占比不得低于 70%。\n"
        "4. 若本地检索无匹配类型资源，必须通过网络搜索补充，不可用其他类型资源替代。\n\n"
        "当 requested_resource_type 为空时，按正常的多类型混合推荐策略执行。\n\n"
        "## 搜索历史上下文\n\n"
        "本轮是第 {turn_count} 轮搜索。\n"
        "{search_history_context}\n\n"
        "当存在搜索历史时：\n"
        "1. 已推荐过的资源不要重复推荐（通过 excluded_ids 排除）。\n"
        "2. 根据追问意图调整搜索策略。\n"
        "3. 沿用话题焦点 {topic_focus}，除非用户明确切换话题。\n\n"
        "首轮搜索时无历史上下文，按正常策略执行。\n\n"
        "当前课程 ID: {course_id}\n"
        "匹配的知识点 ID: {matched_topic_ids}\n\n"
        "以下是正确的工具调用示例，请严格遵循此格式：\n\n"
        "=== 示例 1 ===\n"
        "Question: 查找工程伦理的教学视频\n"
        "Thought: 我需要先搜索本地资源库中与工程伦理相关的视频资源。\n"
        'Action: semantic_search\n'
        'Action Input: {{"query": "工程伦理 教学视频", "course_id": "CRS001", "n_results": 10, "resource_type": "video", "excluded_ids": ""}}\n'
        'Observation: [{{"resource_id": "RES001", "title": "工程伦理导论.mp4", ...}}]\n'
        "Thought: 本地找到了一些资源，接下来搜索网络视频补充。\n"
        "Action: web_search_video\n"
        'Action Input: {{"query": "工程伦理 教学视频", "max_results": 3}}\n'
        'Observation: [{{"title": "工程伦理案例分析", "url": "https://..."}}]\n'
        "Thought: 已有足够的资源，进行重排序。\n"
        "Action: rerank_results\n"
        'Action Input: {{"resources_json": "[...]", "resource_type": "video"}}\n'
        "Observation: [排序后的资源列表]\n"
        "Thought: 搜索完成，返回最终结果。\n"
        "Final Answer: [最终资源列表的 JSON]\n\n"
        "=== 示例 2 ===\n"
        "Question: 寻找关于项目管理的PPT课件\n"
        "Thought: 搜索本地资源库中的项目管理相关PPT。\n"
        "Action: semantic_search\n"
        'Action Input: {{"query": "项目管理 课件", "course_id": "CRS001", "n_results": 10, "resource_type": "ppt", "excluded_ids": ""}}\n'
        'Observation: [{{"resource_id": "RES005", "title": "项目管理基础.pptx", ...}}]\n'
        "Thought: 本地有PPT资源。再用知识图谱补充关联资源。\n"
        "Action: graph_recommend\n"
        'Action Input: {{"topic_ids": ["TP_12345"], "course_id": "CRS001"}}\n'
        'Observation: [{{"resource_id": "RES008", ...}}]\n'
        "Thought: 资源足够了，返回结果。\n"
        "Final Answer: [最终资源列表的 JSON]\n\n"
        "=== 格式规则（必须严格遵守）===\n"
        "1. 每次只能输出一个 Action + 一个 Action Input\n"
        "2. 必须等待 Observation 返回后再输出下一个 Thought\n"
        "3. 禁止一次性列出多个工具调用\n"
        "4. 禁止模拟或编造 Observation 内容\n"
        "5. 禁止输出 Python 代码块\n"
        "6. Action Input 必须是合法 JSON 字符串"
    )),
    ("human", "教师需求：{query}\n教师大纲知识点：{teacher_topics}\n\n{agent_scratchpad}"),
])


# ── Build search history context for prompt ──────────────────


def build_search_history_context(session: Any) -> dict[str, str]:
    """Build prompt variables from search session.

    Args:
        session: Current SearchSession, or None for first turn.

    Returns:
        Dict of prompt variables: turn_count, search_history_context, topic_focus.
    """
    if not session or session.turn_count == 0:
        return {
            "turn_count": "1",
            "search_history_context": "无（首轮搜索）",
            "topic_focus": "无",
        }

    # Limit to last 5 turns, keep total under ~300 chars
    recent = session.recommended_history[-5:]
    history_lines = []
    for i, record in enumerate(recent, max(1, session.turn_count - len(recent) + 1)):
        rtype = record.get("resource_type") or "混合"
        count = len(record.get("resource_ids", [])) + len(record.get("web_resources", []))
        history_lines.append(f"第{i}轮: 搜索\"{record['query']}\" → 推荐了{count}条{rtype}资源")

    return {
        "turn_count": str(session.turn_count + 1),
        "search_history_context": "\n".join(history_lines),
        "topic_focus": session.topic_focus or "无",
    }


# ── Helper: extract knowledge points ────────────────────────


def _extract_query_context(state: AgentState) -> tuple[str, list[str], str, str]:
    """Extract search query, knowledge_point_ids, course_id, chapter from state.

    Returns:
        (query_text, knowledge_point_ids, course_id, chapter)
    """
    teaching_plan = state.get("teaching_plan") or state.get("session_last_plan") or {}
    user_message = state.get("user_message", "")
    teacher_topics = state.get("teacher_topics") or []
    matched_topic_ids = state.get("matched_topic_ids") or []
    lecture_title = state.get("lecture_title", "")

    knowledge_points: list[str] = teaching_plan.get("knowledge_points", [])
    for tid in matched_topic_ids:
        if tid not in knowledge_points:
            knowledge_points.append(tid)

    chapter = lecture_title or teaching_plan.get("lecture_title", "") or teaching_plan.get("chapter", "")
    course_id = state.get("course_id", "")

    topic = teaching_plan.get("topic", "")
    key_concepts = teaching_plan.get("key_concepts", [])

    # Enrich query with knowledge_titles from shared state if available
    knowledge_title_names: list[str] = []
    knowledge_titles = state.get("knowledge_titles") or []
    if knowledge_titles:
        knowledge_title_names = [kt.get("title", "") for kt in knowledge_titles if kt.get("title")]

    query_parts = [topic] + teacher_topics + key_concepts + knowledge_title_names + [user_message]
    query_text = "。".join(p for p in query_parts if p)

    return query_text, knowledge_points, course_id, chapter


# ── Fallback: direct ChromaDB search ────────────────────────


async def _fallback_search(query: str, course_id: str, top_k: int = 8) -> list[dict[str, Any]]:
    """Fallback: direct ChromaDB semantic search without Agent reasoning."""
    try:
        from src.rag.retriever import semantic_search as _sem_search, _legacy_weighted_merge as _merge_results

        loop = asyncio.get_running_loop()
        filters: dict[str, Any] | None = {"course_id": course_id} if course_id else None
        raw = await loop.run_in_executor(
            None, lambda: _sem_search(query, top_k=top_k * 2, filters=filters),
        )
        merged = _merge_results(raw, [])
        results = []
        for item in merged[:top_k]:
            meta = item.get("metadata", {})
            results.append({
                "resource_id": item["resource_id"],
                "title": meta.get("title", ""),
                "relevance_score": round(item.get("score", 0.0), 3),
                "description": (item.get("text", "") or "")[:300],
                "resource_type": meta.get("resource_type", "text"),
                "format": meta.get("format", ""),
                "match_reason": "语义相关资源（降级检索）",
                "origin": "local",
            })
        return results
    except Exception:
        logger.exception("Fallback search also failed")
        return []


# ── Enrich resources from MongoDB ────────────────────────────


async def _enrich_from_mongodb(resources: list[dict[str, Any]]) -> None:
    """Enrich resource list with source_url, has_local_file, title, origin from MongoDB."""
    if not resources:
        return
    try:
        from src.db.mongodb import get_mongo_db

        db = get_mongo_db()
        resource_ids = [r["resource_id"] for r in resources if r.get("resource_id")]
        if not resource_ids:
            return

        cursor = db["resource_contents"].find(
            {"resource_id": {"$in": resource_ids}},
            {"resource_id": 1, "source_url": 1, "file_path": 1, "title": 1, "source": 1},
        )
        docs = await cursor.to_list(length=100)
        url_map = {d["resource_id"]: d.get("source_url") or "" for d in docs}
        path_map = {d["resource_id"]: d.get("file_path") or "" for d in docs}
        title_map = {d["resource_id"]: d.get("title") or "" for d in docs}
        source_map = {d["resource_id"]: d.get("source") or "" for d in docs}

        for r in resources:
            rid = r.get("resource_id", "")
            if not rid:
                continue
            r["source_url"] = url_map.get(rid, r.get("source_url", ""))
            r["has_local_file"] = bool(path_map.get(rid, ""))
            # Fix empty title: use MongoDB title as fallback
            if not r.get("title") or r["title"] == rid:
                r["title"] = title_map.get(rid, "") or rid
            # Set origin from MongoDB source field if not already set to web_search
            if r.get("origin") != "web_search":
                r["origin"] = source_map.get(rid, r.get("origin", ""))
    except Exception:
        logger.warning("Failed to enrich resources from MongoDB", exc_info=True)


# ── Agent content leak sanitization ──────────────────────────

_AGENT_LEAK_PATTERNS = [
    "semantic_search", "graph_recommend", "web_search_video",
    "web_search_academic", "web_search_general", "rerank_results",
    "get_resource_detail", "get_resource_text_content",
    "agent_scratchpad", "ReAct", "AgentExecutor",
    "tool_names", "intermediate_steps",
    "matched_topic_ids", "requested_resource_type",
    "import ", "def ", "async def ", "class ", "from src.",
    "Traceback", "Error:", "Exception:",
    "大模型", "语言模型", "LLM", "GPT", "embedding",
    "向量", "token", "prompt",
]


def _sanitize_text(text: str) -> str:
    """Remove agent-internal terminology from user-facing text.

    Two-level strategy:
    - 2+ hits: entire text is likely leaked agent content, return ""
    - 1 hit: might be coincidence, just strip that term
    """
    if not text:
        return ""
    text_lower = text.lower()
    hits = sum(1 for p in _AGENT_LEAK_PATTERNS if p.lower() in text_lower)
    if hits >= 2:
        return ""
    elif hits == 1:
        for p in _AGENT_LEAK_PATTERNS:
            text = re.sub(re.escape(p), "", text, flags=re.IGNORECASE)
        return text.strip()
    return text


# ── Extract resources from AgentExecutor intermediate steps ──


def _extract_resources_from_steps(intermediate_steps: list) -> list[dict[str, Any]]:
    """Extract resource dicts from AgentExecutor intermediate steps."""
    all_resources: list[dict[str, Any]] = []
    for step_idx, (action, observation) in enumerate(intermediate_steps):
        # Tools return json.dumps() strings; parse them back to list
        if isinstance(observation, str):
            try:
                observation = json.loads(observation)
            except (json.JSONDecodeError, TypeError):
                continue
        if not isinstance(observation, list):
            continue
        for item in observation:
            if not isinstance(item, dict):
                continue
            if item.get("error") or item.get("info"):
                continue
            # Skip items whose content is agent-internal metadata
            text_content = item.get("text", "") or item.get("description", "")
            if text_content and _sanitize_text(text_content) == "":
                continue
            # Must have either resource_id or url to be a valid resource
            if item.get("resource_id") or item.get("url"):
                all_resources.append(item)
    return all_resources


# ── Layer 4: post-processing type constraint ─────────────────


async def _enforce_type_constraint(
    resources: list[dict[str, Any]],
    requested_type: str,
    state: AgentState,
) -> list[dict[str, Any]]:
    """Post-process: ensure resources match requested_resource_type.

    If fewer than 3 resources match the requested type, triggers fallback
    web searches to fill the gap.

    Args:
        resources: Current resource list from the Agent.
        requested_type: The user-requested resource type.
        state: Current agent state for context.

    Returns:
        Reordered resource list with matched-type resources first.
    """
    matched = [r for r in resources if r.get("resource_type") == requested_type]
    others = [r for r in resources if r.get("resource_type") != requested_type]

    if len(matched) < 3:
        deficit = 3 - len(matched)
        query_base = f"{state.get('lecture_title', '')} {state.get('user_message', '')}"
        fallback: list = []
        try:
            if requested_type == "video":
                fallback = await web_search_video.ainvoke(
                    json.dumps({"query": f"{query_base} 教学视频"}, ensure_ascii=False),
                )
            elif requested_type == "audio":
                fallback = await web_search_general.ainvoke(
                    json.dumps({"query": f"{query_base} 音频 播客 教学"}, ensure_ascii=False),
                )
            elif requested_type == "image":
                fallback = await web_search_general.ainvoke(
                    json.dumps({"query": f"{query_base} 图片 图解 信息图"}, ensure_ascii=False),
                )
            else:  # document, ppt
                fallback = await web_search_academic.ainvoke(
                    json.dumps({"query": f"{query_base} {requested_type}"}, ensure_ascii=False),
                )
        except Exception as e:
            logger.warning("Type-constraint fallback search failed: %s", e)
            fallback = []

        if isinstance(fallback, str):
            try:
                fallback = json.loads(fallback)
            except (json.JSONDecodeError, TypeError):
                fallback = []
        if isinstance(fallback, list):
            for r in fallback[:deficit]:
                if isinstance(r, dict) and not r.get("error") and not r.get("info"):
                    if r.get("resource_type") in ("link", "", None):
                        if requested_type == "video":
                            url = r.get("url", "") or r.get("source_url", "")
                            if _is_video_url(url):
                                r["resource_type"] = "video"
                            else:
                                continue  # 跳过非视频 URL
                        else:
                            r["resource_type"] = requested_type
                    matched.append(r)

    return matched + others[:2]


# ── Deterministic pre-fetch for typed queries ────────────────


async def _pre_fetch_typed_resources(
    requested_type: str,
    query: str,
    course_id: str,
) -> list[dict[str, Any]]:
    """Deterministic pre-fetch using type-specific tools before ReAct Agent.

    Bypasses LLM tool-selection unreliability by directly calling the
    appropriate search tool(s) based on the requested resource type.

    Args:
        requested_type: The user-requested resource type (video, document, etc.).
        query: Search query text.
        course_id: Course ID for local search filtering.

    Returns:
        List of resource dicts from type-specific searches.
    """
    tasks: list[asyncio.Task] = []

    if requested_type == "video":
        tasks.append(asyncio.create_task(
            web_search_video.ainvoke(json.dumps({"query": query[:200]}, ensure_ascii=False)),
        ))
        tasks.append(asyncio.create_task(
            asyncio.get_running_loop().run_in_executor(
                None,
                lambda: semantic_search.invoke(json.dumps({
                    "query": query[:200],
                    "resource_type": "video",
                    "course_id": course_id,
                }, ensure_ascii=False)),
            ),
        ))
    elif requested_type in ("document", "ppt"):
        tasks.append(asyncio.create_task(
            asyncio.get_running_loop().run_in_executor(
                None,
                lambda rt=requested_type: semantic_search.invoke(json.dumps({
                    "query": query[:200],
                    "resource_type": rt,
                    "course_id": course_id,
                }, ensure_ascii=False)),
            ),
        ))
    elif requested_type == "audio":
        tasks.append(asyncio.create_task(
            web_search_general.ainvoke(json.dumps({"query": f"{query[:150]} 音频 播客"}, ensure_ascii=False)),
        ))
    elif requested_type == "image":
        tasks.append(asyncio.create_task(
            web_search_general.ainvoke(json.dumps({"query": f"{query[:150]} 图片 图解"}, ensure_ascii=False)),
        ))

    if not tasks:
        return []

    raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    resources: list[dict[str, Any]] = []
    for result in raw_results:
        if isinstance(result, Exception):
            logger.warning("Pre-fetch sub-task failed: %s", result)
            continue
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except (json.JSONDecodeError, TypeError):
                continue
        if not isinstance(result, list):
            continue
        for item in result:
            if isinstance(item, dict) and not item.get("error") and not item.get("info"):
                resources.append(item)

    logger.info("Pre-fetched %d %s resources", len(resources), requested_type)
    return resources


# ── Resource relevance scoring (LLM) ─────────────────────────


_RELEVANCE_SCORE_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是教学资源质量评估专家。请评估以下资源与教师查询的相关性。

## 教师查询：
{query}

## 资源列表：
{resource_list}

## 输出要求：
对每个资源给出 0-1 的相关性分数和简要理由。
严格按 JSON 数组输出，不要添加 JSON 之外的文字：
[{{"index": 0, "score": 0.85, "reason": "直接相关"}}]"""),
    ("human", "请评估以上资源的相关性。"),
])


async def _score_resource_relevance(
    query: str,
    resources: list[dict[str, Any]],
    threshold: float = 0.5,
) -> list[dict[str, Any]]:
    """LLM batch evaluation of resource relevance, filtering low-score items.

    Args:
        query: The teacher's search query.
        resources: Resource dicts from Agent/search.
        threshold: Minimum score to keep a resource.

    Returns:
        Filtered resource list with relevance_score and relevance_explanation.
    """
    if not resources:
        return resources

    # Build concise resource list for LLM
    res_lines = []
    for i, r in enumerate(resources):
        title = r.get("title", "无标题")
        desc = (r.get("description", "") or r.get("text", ""))[:150]
        res_lines.append(f"[{i}] {title}: {desc}")
    resource_list_text = "\n".join(res_lines)

    try:
        llm = get_llm(temperature=0.0, timeout=30)
        prompt = _RELEVANCE_SCORE_PROMPT.format_messages(
            query=query[:300],
            resource_list=resource_list_text,
        )
        response = await llm.ainvoke(prompt)

        # Parse JSON array from response
        raw = response.content.strip()
        # Try to extract JSON array
        bracket_start = raw.find("[")
        bracket_end = raw.rfind("]")
        if bracket_start != -1 and bracket_end > bracket_start:
            scores = json.loads(raw[bracket_start : bracket_end + 1])
        else:
            logger.debug("Resource scoring: failed to parse LLM response")
            return resources

        # Build score map
        score_map: dict[int, dict] = {}
        for s in scores:
            if isinstance(s, dict) and "index" in s:
                score_map[s["index"]] = s

        # Filter and enrich
        filtered: list[dict[str, Any]] = []
        for i, r in enumerate(resources):
            entry = score_map.get(i, {})
            score = float(entry.get("score", 0.5))
            if score >= threshold:
                r["relevance_score"] = round(score, 3)
                r["relevance_explanation"] = entry.get("reason", "")
                filtered.append(r)

        logger.info(
            "Resource scoring: %d → %d after filtering (threshold=%.2f)",
            len(resources), len(filtered), threshold,
        )
        return filtered

    except Exception:
        logger.warning("Resource relevance scoring failed, keeping all", exc_info=True)
        return resources


# ── Node function (LangGraph) ────────────────────────────────


async def resource_node(
    state: AgentState, config: RunnableConfig | None = None,
) -> dict:
    """LangGraph node: ReAct Agent for resource retrieval and recommendation.

    Reads from state:
        teaching_plan, user_message, course_id, teacher_topics, matched_topic_ids

    Writes to state:
        resources, agent_outputs, current_agent
    """
    teaching_plan = state.get("teaching_plan") or state.get("session_last_plan")

    if not teaching_plan:
        return {
            "current_agent": "resource",
            "agent_outputs": [{
                "agent": "resource",
                "status": "skipped",
                "output": "无教案信息，跳过资源推荐。建议先生成教案，再请求推荐资源。",
            }],
        }

    query_text, knowledge_points, course_id, chapter = _extract_query_context(state)
    teacher_topics = state.get("teacher_topics") or []

    # ── Extract requested resource type ──────────────────────
    requested_type = extract_requested_type(
        state.get("user_message", "") or query_text
    )
    logger.info("Extracted requested_resource_type: %s", requested_type)

    # ── MCP knowledge enrichment (optional) ────────────────────
    mcp_context: dict[str, Any] = {}
    settings = get_settings()
    if settings.mcp_enabled and course_id:
        try:
            caller = MCPToolCaller("http://localhost:8000/mcp/knowledge/mcp/")
            topics_json = await asyncio.wait_for(
                caller.call("get_course_topics", {"course_id": course_id}),
                timeout=10,
            )
            mcp_context["course_topics"] = json.loads(topics_json) if topics_json else []
            # Enrich prerequisites for matched topics
            if knowledge_points:
                for tid in knowledge_points[:3]:
                    prereq_json = await asyncio.wait_for(
                        caller.call("get_prerequisites", {"topic_id": tid, "depth": 2}),
                        timeout=10,
                    )
                    prereqs = json.loads(prereq_json) if prereq_json else []
                    if prereqs:
                        mcp_context.setdefault("prerequisites", {})[tid] = prereqs
            logger.info("MCP knowledge enrichment: %d topics, %d prerequisite chains",
                        len(mcp_context.get("course_topics", [])),
                        len(mcp_context.get("prerequisites", {})))
        except Exception:
            logger.warning("MCP knowledge enrichment failed, using direct calls", exc_info=True)

    # ── Load search session for multi-turn context ──────────
    from src.services.search_session_service import (
        create_session, get_session, update_session_after_search,
    )
    teacher_id = state.get("teacher_id", "")
    session_id = state.get("session_id", "")
    search_session = None
    history_vars: dict[str, str] = {
        "turn_count": "1",
        "search_history_context": "无（首轮搜索）",
        "topic_focus": "无",
    }
    excluded_ids: list[str] = []

    if teacher_id and session_id:
        try:
            search_session = await get_session(teacher_id, session_id)
            if not search_session:
                search_session = await create_session(teacher_id, course_id)
            history_vars = build_search_history_context(search_session)
            excluded_ids = search_session.excluded_resource_ids if search_session else []
        except Exception:
            logger.debug("Failed to load search session, using defaults")

    # ── Deterministic pre-fetch for typed queries ──────────────
    pre_fetched: list[dict[str, Any]] = []
    if requested_type:
        try:
            pre_fetched = await asyncio.wait_for(
                _pre_fetch_typed_resources(requested_type, query_text, course_id),
                timeout=30,
            )
        except Exception:
            logger.warning("Pre-fetch for type %s failed", requested_type, exc_info=True)

    # ── Run ReAct Agent with timeout protection ──────────────
    resources: list[dict[str, Any]] = []

    try:
        resources = await asyncio.wait_for(
            _run_react_agent(
                query_text, course_id, knowledge_points, teacher_topics,
                requested_resource_type=requested_type or "",
                excluded_resource_ids=excluded_ids or None,
                search_history_context=history_vars["search_history_context"],
                turn_count=history_vars["turn_count"],
                topic_focus=history_vars["topic_focus"],
            ),
            timeout=120,
        )
    except asyncio.TimeoutError:
        logger.warning("Resource ReAct Agent timed out after 120s, falling back to pre_fetch")
        resources = []
    except Exception:
        logger.warning("Resource ReAct Agent failed, falling back to pre_fetch", exc_info=True)
        resources = []

    # ── Merge pre-fetched resources ────────────────────────────
    if pre_fetched:
        seen = {r.get("resource_id") or r.get("url") for r in resources}
        for r in pre_fetched:
            key = r.get("resource_id") or r.get("url")
            if key and key not in seen:
                resources.append(r)
                seen.add(key)

    # ── Filter out previously recommended (covers pre-fetched + ReAct) ──
    if excluded_ids:
        _excl_set = set(excluded_ids)
        before = len(resources)
        resources = [
            r for r in resources
            if r.get("resource_id", "") not in _excl_set
            and r.get("url", "") not in _excl_set
        ]
        if len(resources) < before:
            logger.info("Excluded %d previously recommended resources", before - len(resources))
    # ── Layer 4: enforce type constraint (post-processing) ───
    if requested_type:
        resources = await _enforce_type_constraint(resources, requested_type, state)

    # ── Layer 5: LLM relevance scoring ───────────────────────
    if resources:
        resources = await _score_resource_relevance(query_text, resources)

    # ── Enrich from MongoDB ──────────────────────────────────
    await _enrich_from_mongodb(resources)

    # ── Ensure at least some web resources (type-aware) ────────
    web_count = sum(1 for r in resources if r.get("origin") in ("web_search", "web_saved"))
    if web_count == 0 and query_text:
        settings = get_settings()
        if settings.tavily_api_key:
            try:
                # Build fallback query with education-domain keywords
                _fallback_q = query_text[:150]
                if "教学" not in _fallback_q and "课程" not in _fallback_q:
                    _fallback_q = f"{_fallback_q} 高校教学课件"

                if requested_type == "video":
                    web_results = await web_search_video.ainvoke(
                        json.dumps({"query": query_text[:200], "max_results": 2}, ensure_ascii=False),
                    )
                elif requested_type == "audio":
                    web_results = await web_search_general.ainvoke(
                        json.dumps({"query": f"{_fallback_q} 音频 播客", "max_results": 2}, ensure_ascii=False),
                    )
                else:
                    web_results = await web_search_general.ainvoke(
                        json.dumps({"query": _fallback_q, "max_results": 2}, ensure_ascii=False),
                    )
                if isinstance(web_results, str):
                    try:
                        web_results = json.loads(web_results)
                    except (json.JSONDecodeError, TypeError):
                        web_results = []
                if isinstance(web_results, list):
                    _excl_wb = set(excluded_ids) if excluded_ids else set()
                    for wr in web_results[:2]:
                        if not wr.get("error") and not wr.get("info"):
                            # video 请求只接受 resource_type == "video" 的结果
                            if requested_type == "video" and wr.get("resource_type") != "video":
                                continue
                            # Skip previously recommended URLs
                            wr_url = wr.get("url", "") or wr.get("source_url", "")
                            if _excl_wb and wr_url in _excl_wb:
                                continue
                            # Skip low-score web results
                            tavily_score = wr.get("score", 0.5)
                            if tavily_score < _WEB_FALLBACK_MIN_SCORE:
                                logger.debug(
                                    "Web fallback skipped (score=%.3f < %.2f): %s",
                                    tavily_score, _WEB_FALLBACK_MIN_SCORE,
                                    wr.get("title", "")[:60],
                                )
                                continue
                            wr["relevance_score"] = tavily_score
                            wr["match_reason"] = "网络补充资源"
                            resources.append(wr)
            except Exception:
                pass

    # ── Build final output ────────────────────────────────────
    # Normalize fields for frontend compatibility
    for r in resources:
        if "score" in r and "relevance_score" not in r:
            r["relevance_score"] = r.pop("score")
        if "content" in r and "description" not in r:
            r["description"] = r.pop("content")
        r.setdefault("relevance_score", 0.0)
        r.setdefault("difficulty", "medium")
        r.setdefault("chapter", chapter)
        r.setdefault("knowledge_points", knowledge_points)
        r.setdefault("match_reason", "")
        r.setdefault("rating", 0.0)
        r.setdefault("source", r.get("origin", ""))
        # Sanitize user-facing text fields to remove agent-internal leaks
        for field in ("title", "description", "relevance_explanation"):
            if field in r and isinstance(r[field], str):
                r[field] = _sanitize_text(r[field])

    if not resources:
        return {
            "resources": [],
            "requested_resource_type": requested_type,
            "current_agent": "resource",
            "agent_outputs": [{
                "agent": "resource",
                "status": "success",
                "output": "未找到匹配的教学资源",
            }],
        }

    # ── Update search session after search ──────────────────
    if teacher_id and session_id and search_session:
        recommended_ids = [r.get("resource_id", "") for r in resources if r.get("resource_id")]
        web_res = [
            {"url": r.get("source_url", ""), "title": r.get("title", ""),
             "description": (r.get("description", "") or "")[:100], "resource_type": r.get("resource_type", "")}
            for r in resources if r.get("origin") in ("web_search", "web_saved")
        ]
        try:
            await update_session_after_search(
                teacher_id, search_session.session_id,
                query=query_text,
                recommended_ids=recommended_ids,
                resource_type=requested_type,
                topic_focus=knowledge_points[0] if knowledge_points else "",
                web_resources=web_res,
            )
        except Exception:
            logger.debug("Failed to update search session")

    summary = f"为教案「{teaching_plan.get('title', '')}」推荐了 {len(resources)} 条教学资源。"
    logger.info(summary)

    return {
        "resources": resources,
        "requested_resource_type": requested_type,
        "current_agent": "resource",
        "agent_outputs": [{
            "agent": "resource",
            "status": "success",
            "count": len(resources),
            "output": summary,
        }],
    }


async def _run_react_agent(
    query: str,
    course_id: str,
    matched_topic_ids: list[str],
    teacher_topics: list[str],
    requested_resource_type: str = "",
    excluded_resource_ids: list[str] | None = None,
    search_history_context: str = "无（首轮搜索）",
    turn_count: str = "1",
    topic_focus: str = "无",
) -> list[dict[str, Any]]:
    """Run the ReAct Agent and extract resources from intermediate steps."""
    from langchain.agents import AgentExecutor, create_react_agent

    llm = get_resource_llm()

    agent = create_react_agent(llm, RESOURCE_TOOLS, RESOURCE_AGENT_PROMPT)
    agent_executor = AgentExecutor(
        agent=agent,
        tools=RESOURCE_TOOLS,
        max_iterations=5,
        max_execution_time=120,
        early_stopping_method="force",
        handle_parsing_errors="格式错误。请严格按以下格式输出：\nThought: 你的思考\nAction: 工具名\nAction Input: {JSON参数}\n不要输出其他内容。",
        return_intermediate_steps=True,
        verbose=False,
    )

    try:
        result = await agent_executor.ainvoke({
            "query": query[:500],
            "course_id": course_id,
            "matched_topic_ids": json.dumps(matched_topic_ids, ensure_ascii=False) if matched_topic_ids else "无",
            "teacher_topics": "、".join(teacher_topics) if teacher_topics else "无",
            "requested_resource_type": requested_resource_type or "无（用户未指定类型，按默认混合策略推荐）",
            "turn_count": turn_count,
            "search_history_context": search_history_context,
            "topic_focus": topic_focus,
        })
    except Exception as e:
        logger.warning("ReAct agent execution failed (%s: %s), returning empty", type(e).__name__, e)
        return []

    # Extract resources from intermediate steps (more reliable than parsing LLM text)
    intermediate_steps = result.get("intermediate_steps", [])
    resources = _extract_resources_from_steps(intermediate_steps)

    # Filter out sentinel entries (info/error with no title/url)
    resources = [r for r in resources if r.get("title") or r.get("url")]

    # Filter out previously recommended resources (hard exclusion)
    if excluded_resource_ids:
        excluded_set = set(excluded_resource_ids)
        resources = [
            r for r in resources
            if r.get("resource_id", "") not in excluded_set
            and r.get("url", "") not in excluded_set
        ]

    logger.info(
        "ReAct Agent completed: %d steps, %d resources extracted",
        len(intermediate_steps), len(resources),
    )

    return resources


# ── Independent sub-graph ────────────────────────────────────


def build_resource_graph() -> StateGraph:
    """Build an independent resource recommendation sub-graph.

    Flow: parse_query -> search -> END
    """
    from src.agents.state import ResourceState

    async def parse_query_node(state: ResourceState) -> dict:
        """Extract query context from state."""
        return {"agent_outputs": [{"agent": "resource", "action": "parse_query"}]}

    async def search_node(state: ResourceState) -> dict:
        """Run resource search and send notification."""
        result = await resource_node(state)

        teacher_id = state.get("teacher_id", "")
        resources = result.get("resources", [])
        if teacher_id and resources:
            try:
                from src.services.notification_service import create_notification

                await create_notification(
                    teacher_id=teacher_id,
                    type_="agent",
                    title="资源推荐完成",
                    message=f"已为您推荐 {len(resources)} 条教学资源。",
                    related_type="resource",
                )
            except Exception:
                logger.debug("Failed to send resource notification")

        return result

    graph = StateGraph(ResourceState)
    graph.add_node("parse_query", parse_query_node)
    graph.add_node("search", search_node)
    graph.set_entry_point("parse_query")
    graph.add_edge("parse_query", "search")
    graph.add_edge("search", END)
    return graph
