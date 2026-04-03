"""Orchestrator Agent: intent classification, memory loading, routing, aggregation."""

from __future__ import annotations

import asyncio
import json
import time

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.analytics import analytics_node
from src.agents.grading import grading_node
from src.agents.llm import get_llm
from src.agents.question import question_node
from src.agents.resource import resource_node
from src.agents.state import AgentState
from src.agents.teaching_design import teaching_design_node
from src.agents.tools.db_tools import load_plan_draft
from src.db.redis_client import redis_get_json, redis_set_json
from src.services import memory_service
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Intent classification prompt ─────────────────────────────

INTENT_CLASSIFICATION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是智教灵犀系统的协调中心。你的职责是分析教师的输入，识别其意图，并提取关键参数。

## 可识别的意图类型：
- lesson_plan: 教师想要生成或修改教学设计/教案
- find_resource: 教师想要查找或获取教学资源
- generate_exam: 教师想要生成题目或试卷
- grade_assignment: 教师想要批改学生作业或测试
- class_analytics: 教师想要查看班级学情分析报告
- lesson_pipeline: 教师想要一条龙完成：先生成教案，再基于教案找资源和出题
- chat: 一般性对话或咨询

## 意图区分说明：
- lesson_pipeline 用于有依赖的串行任务（出题/找资源依赖教案），如"帮我设计教案并找资源出题"
- 多意图格式（intents 数组）用于无依赖的并行任务，如"帮我批改作业，顺便看看学情分析"

## 教师画像：
{teacher_profile}

## 示例：
用户: "帮我准备下周工程伦理这一章的教学设计"
→ {{"intent": "lesson_plan", "confidence": 0.95, "params": {{"chapter": "工程伦理", "detail": "下周课程教学设计"}}}}

用户: "有没有关于项目管理的视频资料"
→ {{"intent": "find_resource", "confidence": 0.9, "params": {{"chapter": "项目管理", "detail": "视频资料"}}}}

用户: "出一套关于团队协作的测试题"
→ {{"intent": "generate_exam", "confidence": 0.95, "params": {{"chapter": "团队协作", "detail": "测试题", "question_types": {{}}}}}}

用户: "出5道选择题3道填空题2道简答题"
→ {{"intent": "generate_exam", "confidence": 0.95, "params": {{"detail": "指定题型出题", "question_types": {{"choice": 5, "fill": 3, "short_answer": 2}}}}}}

用户: "帮我批改学生的作业"
→ {{"intent": "grade_assignment", "confidence": 0.9, "params": {{"detail": "批改作业"}}}}

用户: "看看班级最近的学习情况怎么样"
→ {{"intent": "class_analytics", "confidence": 0.9, "params": {{"detail": "班级学情"}}}}

用户: "你好，你能做什么"
→ {{"intent": "chat", "confidence": 0.85, "params": {{"detail": "功能咨询"}}}}

用户: "帮我做个教案，顺便出几道题"
→ {{"intent": "lesson_pipeline", "confidence": 0.9, "params": {{"detail": "教案+资源+出题"}}}}

用户: "帮我设计教案并推荐资源出几道题"
→ {{"intent": "lesson_pipeline", "confidence": 0.95, "params": {{"detail": "教案+资源+出题"}}}}

用户: "帮我批改作业，顺便看看学情分析"
→ {{"intents": ["grade_assignment", "class_analytics"], "confidence": 0.9, "params": {{"detail": "批改+学情"}}}}

用户: "帮我看看那个东西"
→ {{"intent": "chat", "confidence": 0.3, "params": {{"detail": "模糊请求"}}}}

## 输出要求：
严格输出 JSON 格式，不要添加任何其他文字。
- 单意图: {{"intent": "<意图类型>", "confidence": 0.0-1.0, "params": {{"chapter": "<章节或null>", "detail": "<补充说明>"}}}}
- 多意图（消息同时涉及多个任务）: {{"intents": ["intent1", "intent2"], "confidence": 0.0-1.0, "params": {{"detail": "<补充说明>"}}}}
- 当 intent 为 generate_exam 时，额外在 params 中返回 question_types 字段：如果用户明确指定了题型和数量，则提取为 {{"choice": int, "fill": int, "true_false": int, "short_answer": int, "essay": int}}（只包含用户指定的题型）；否则返回空对象 {{}}
- 如果消息模糊无法确定意图，confidence 应低于 0.5"""),
    ("human", "{user_message}"),
])

# ── Aggregation prompt ────────────────────────────────────────

AGGREGATION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是智教灵犀系统的汇总助手。请根据各模块的执行结果，为教师生成简洁友好的中文总结回复。

## 用户原始请求：
{user_message}

## 各模块输出：
{agent_outputs}

## 要求：
1. 用中文自然语言总结完成情况
2. 如果有教案，简要概述要点
3. 如果有资源推荐，列出推荐数量
4. 如果有题目生成，说明题目数量和总分
5. 如果有批改结果，说明准确率和需复核数
6. 如果有学情分析，概述关键发现
7. 如果有错误，委婉告知教师哪些功能暂时不可用
8. 语气亲切专业"""),
])

# ── Valid intents ─────────────────────────────────────────────

VALID_INTENTS = frozenset({
    "lesson_plan",
    "find_resource",
    "generate_exam",
    "grade_assignment",
    "class_analytics",
    "lesson_pipeline",
    "chat",
    "clarify",
    "parallel",
})

# ── Context whitelist per intent (5.B) ────────────────────────

CONTEXT_WHITELIST: dict[str, dict[str, list[str]]] = {
    "lesson_plan": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "teacher_profile", "memory_context", "outline_id", "lecture_title",
                 "teacher_topics", "matched_topic_ids", "lecture_description",
                 "class_hours", "reference_content", "prior_plan_id", "prior_version",
                 "teaching_plan", "session_last_plan",
                 "plan_variants", "selected_variant",
                 "messages", "agent_outputs", "errors"],
        "clear": ["resources", "question_set", "grading_input", "grading_result",
                  "analytics_report"],
    },
    "find_resource": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "teacher_profile", "memory_context", "lecture_title", "teacher_topics",
                 "matched_topic_ids", "teaching_plan", "session_last_plan",
                 "requested_resource_type",
                 "messages", "agent_outputs", "errors"],
        "clear": ["question_set", "grading_input", "grading_result", "analytics_report"],
    },
    "generate_exam": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "teacher_profile", "memory_context", "teaching_plan", "session_last_plan",
                 "lecture_title", "matched_topic_ids", "reference_content",
                 "messages", "agent_outputs", "errors"],
        "clear": ["resources", "grading_input", "grading_result", "analytics_report"],
    },
    "lesson_pipeline": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "teacher_profile", "memory_context", "outline_id", "lecture_title",
                 "teacher_topics", "matched_topic_ids", "lecture_description",
                 "class_hours", "reference_content", "prior_plan_id", "prior_version",
                 "teaching_plan", "session_last_plan",
                 "plan_variants", "selected_variant",
                 "messages", "agent_outputs", "errors"],
        "clear": ["grading_input", "grading_result", "analytics_report"],
    },
    "grade_assignment": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "grading_input", "messages", "agent_outputs", "errors"],
        "clear": ["teaching_plan", "resources", "question_set", "analytics_report",
                  "reference_content"],
    },
    "class_analytics": {
        "keep": ["user_message", "teacher_id", "course_id", "class_id", "session_id", "intent",
                 "messages", "agent_outputs", "errors"],
        "clear": ["teaching_plan", "resources", "question_set", "grading_input",
                  "grading_result", "reference_content"],
    },
}

# ── Confidence threshold (5.D) ────────────────────────────────

CONFIDENCE_THRESHOLD = 0.5

# ── Agent map for parallel execution (5.E) ────────────────────

AGENT_MAP = {
    "lesson_plan": teaching_design_node,
    "find_resource": resource_node,
    "generate_exam": question_node,
    "grade_assignment": grading_node,
    "class_analytics": analytics_node,
}

# ── Session status helpers ────────────────────────────────────

SESSION_TTL = 86400  # 24 hours — aligned with dialogue TTL


async def _save_session_status(
    session_id: str, status: str, *, intent: str = "", agents_done: list[str] | None = None,
    error: str = "", last_plan_id: str = "",
) -> None:
    """Save workflow session status to Redis for status queries."""
    if not session_id:
        return
    try:
        # Read existing session data to preserve fields like last_plan_id
        existing = await redis_get_json(f"session:{session_id}") or {}

        data: dict = {
            "session_id": session_id,
            "status": status,
            "intent": intent,
            "agents_done": agents_done or [],
            "error": error,
            "updated_at": time.time(),
        }
        # Preserve last_plan_id from previous save if not provided
        if last_plan_id:
            data["last_plan_id"] = last_plan_id
        elif existing.get("last_plan_id"):
            data["last_plan_id"] = existing["last_plan_id"]

        await redis_set_json(
            f"session:{session_id}",
            data,
            ttl=SESSION_TTL,
        )
    except Exception:
        logger.debug("Failed to save session status for %s", session_id)


# ── Error-safe node wrapper ──────────────────────────────────


def _safe_node(agent_name: str, node_fn):
    """Wrap an agent node so that exceptions produce error state instead of crashing.

    Also logs execution time for performance analysis.
    """

    async def wrapper(state: AgentState) -> dict:
        t0 = time.time()
        try:
            result = await node_fn(state)
            elapsed = time.time() - t0
            logger.info("Agent '%s' completed in %.1fs", agent_name, elapsed)
            return result
        except Exception as exc:
            elapsed = time.time() - t0
            logger.exception("Agent '%s' failed after %.1fs", agent_name, elapsed)
            return {
                "current_agent": agent_name,
                "errors": [{"agent": agent_name, "error": str(exc)}],
                "agent_outputs": [
                    {"agent": agent_name, "status": "error", "output": f"{agent_name} 执行出错，请稍后重试"}
                ],
            }

    wrapper.__name__ = f"safe_{agent_name}"
    wrapper.__qualname__ = f"safe_{agent_name}"
    return wrapper


# ── Session helpers ───────────────────────────────────────────


async def _load_last_plan_from_session(session_id: str) -> dict | None:
    """Load the last teaching_plan draft referenced by a session.

    Checks Redis session status for the most recent plan_id, then loads
    the draft from Redis plan_draft store.
    """
    try:
        session_data = await redis_get_json(f"session:{session_id}")
        if not session_data:
            return None
        # Session status stores intent; if last intent was lesson_plan,
        # look for plan_draft via agent_outputs
        last_plan_id = session_data.get("last_plan_id")
        if last_plan_id:
            return await load_plan_draft(last_plan_id)
    except Exception:
        logger.debug("Failed to load last plan from session %s", session_id)
    return None


# ── Node functions ────────────────────────────────────────────


async def identify_intent(state: AgentState) -> dict:
    """Node: classify user intent via LLM and extract parameters."""
    t0 = time.time()
    llm = get_llm(temperature=0.1)
    user_message = state.get("user_message", "")
    teacher_profile = state.get("teacher_profile")

    profile_summary = "暂无教师画像信息"
    if teacher_profile:
        profile_summary = json.dumps(teacher_profile, ensure_ascii=False, default=str)

    prompt = INTENT_CLASSIFICATION_PROMPT.format_messages(
        teacher_profile=profile_summary,
        user_message=user_message,
    )

    response = await llm.ainvoke(prompt)
    raw = response.content.strip()

    # Parse JSON from LLM response
    intent = "chat"
    params: dict = {}
    confidence = 1.0
    parallel_intents: list[str] | None = None

    try:
        # Handle possible markdown code blocks
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        confidence = float(parsed.get("confidence", 1.0))
        params = parsed.get("params", {})

        # Check for multi-intent
        if "intents" in parsed and isinstance(parsed["intents"], list) and len(parsed["intents"]) > 1:
            # Multi-intent: validate each
            valid_multi = [i for i in parsed["intents"] if i in VALID_INTENTS and i not in ("chat", "clarify", "parallel")]
            if len(valid_multi) > 1:
                intent = "parallel"
                parallel_intents = valid_multi
                logger.info("Multi-intent detected: %s (confidence=%.2f)", valid_multi, confidence)
            elif valid_multi:
                intent = valid_multi[0]
            else:
                intent = "chat"
        else:
            intent = parsed.get("intent", "chat")
    except (json.JSONDecodeError, IndexError, ValueError):
        logger.warning("Failed to parse intent JSON, defaulting to chat: %s", raw)
        intent = "chat"
        confidence = 0.0

    # Low confidence → clarify (5.D)
    if confidence < CONFIDENCE_THRESHOLD and intent != "chat":
        logger.info("Low confidence %.2f for intent '%s', routing to clarify", confidence, intent)
        intent = "clarify"
        parallel_intents = None

    # Validate intent
    if intent not in VALID_INTENTS:
        logger.warning("Unknown intent '%s', defaulting to chat", intent)
        intent = "chat"

    logger.info("Intent classified: %s (confidence=%.2f, params=%s) in %.1fs",
                intent, confidence, params, time.time() - t0)

    # Save session status
    session_id = state.get("session_id", "")
    await _save_session_status(session_id, "routing", intent=intent)

    result: dict = {
        "intent": intent,
        "current_agent": "orchestrator",
        "agent_outputs": [{"agent": "orchestrator", "action": "identify_intent",
                           "intent": intent, "confidence": confidence, "params": params}],
    }
    if parallel_intents:
        result["parallel_intents"] = parallel_intents

    return result


async def load_memory(state: AgentState) -> dict:
    """Node: load teacher profile, memory context, and dialogue history from memory service.

    Also restores the last teaching_plan from dialogue history if not already
    provided, so that multi-turn refinement works without frontend re-injection.
    """
    teacher_id = state.get("teacher_id", "")
    session_id = state.get("session_id", "")
    user_message = state.get("user_message", "")

    profile_data: dict | None = None
    memory_context = ""
    result: dict = {}

    if teacher_id:
        # Compress dialogue if needed (5.C)
        if session_id:
            try:
                await memory_service.compress_dialogue_if_needed(teacher_id, session_id)
            except Exception:
                logger.debug("Dialogue compression failed (non-fatal)")

        try:
            profile_data = await memory_service.load_teacher_profile(teacher_id)
        except Exception:
            logger.exception("Failed to load teacher profile for %s", teacher_id)

        try:
            memory_context = await memory_service.load_memory_context(teacher_id, user_message)
        except Exception:
            logger.exception("Failed to load memory context for %s", teacher_id)

        # Load dialogue history from Redis for cross-turn context
        if session_id:
            try:
                dialogue_messages = await memory_service.load_dialogue_messages(
                    teacher_id, session_id,
                )
                if dialogue_messages:
                    result["messages"] = dialogue_messages

                    # Restore last plan as session_last_plan (not teaching_plan)
                    # so it doesn't trigger Refine mode in teaching_design_node
                    if not state.get("teaching_plan"):
                        last_plan = await _load_last_plan_from_session(session_id)
                        if last_plan:
                            result["session_last_plan"] = last_plan
                            logger.info(
                                "Restored session_last_plan '%s' from session %s",
                                last_plan.get("plan_id", "?"), session_id,
                            )
            except Exception:
                logger.debug("Failed to load dialogue history (non-fatal)")

    result["teacher_profile"] = profile_data
    result["memory_context"] = memory_context
    return result


# ── Context pruning (5.B) ────────────────────────────────────


async def prepare_context(state: AgentState) -> dict:
    """Node: prune irrelevant state fields before routing to agent."""
    intent = state.get("intent", "chat")
    config = CONTEXT_WHITELIST.get(intent)
    if not config:
        return {}

    updates: dict = {}
    for field in config["clear"]:
        val = state.get(field)
        if val:
            if isinstance(val, list):
                updates[field] = []
            else:
                updates[field] = None

    if updates:
        logger.debug("Context pruned for intent=%s: cleared %s", intent, list(updates.keys()))

    return updates


# ── Clarify node (5.D) ───────────────────────────────────────


async def clarify_node(state: AgentState) -> dict:
    """Node: ask user to clarify ambiguous intent."""
    user_message = state.get("user_message", "")

    msg_preview = user_message[:50] + ("..." if len(user_message) > 50 else "")
    clarify_text = (
        f"您的消息「{msg_preview}」不太明确，请问您是想：\n"
        "1. 生成教案\n"
        "2. 搜索资源\n"
        "3. 出题\n"
        "4. 批改作业\n"
        "5. 查看学情分析\n"
        "请选择或重新描述您的需求。"
    )

    session_id = state.get("session_id", "")
    await _save_session_status(session_id, "completed", intent="clarify", agents_done=["clarify"])

    # Persist dialogue messages for cross-turn continuity
    new_messages = [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": clarify_text},
    ]
    teacher_id = state.get("teacher_id", "")
    if teacher_id and session_id:
        try:
            existing_messages = state.get("messages", [])
            all_messages = list(existing_messages) + new_messages
            await memory_service.save_dialogue_messages(teacher_id, session_id, all_messages)
        except Exception:
            logger.debug("Failed to persist dialogue messages (non-fatal)")

    return {
        "messages": new_messages,
        "agent_outputs": [{"agent": "clarify", "output": clarify_text}],
        "current_agent": "clarify",
    }


# ── Parallel execute node (5.E) ──────────────────────────────


async def parallel_execute(state: AgentState) -> dict:
    """Node: execute multiple agents in parallel for multi-intent requests."""
    intents = state.get("parallel_intents", [])
    tasks = []
    intent_names = []

    for intent in intents:
        node_func = AGENT_MAP.get(intent)
        if node_func:
            tasks.append(_safe_node(intent, node_func)(state))
            intent_names.append(intent)

    if not tasks:
        return {
            "agent_outputs": [{"agent": "parallel", "status": "skipped",
                               "output": "没有可执行的意图"}],
        }

    t0 = time.time()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    elapsed = time.time() - t0

    outputs: list = []
    errors: list = []
    for intent, result in zip(intent_names, results):
        if isinstance(result, Exception):
            outputs.append({"agent": intent, "status": "error", "output": f"{intent} 执行失败"})
            errors.append({"agent": intent, "error": str(result)})
        elif isinstance(result, dict):
            outputs.extend(result.get("agent_outputs", []))
            errors.extend(result.get("errors", []))

    logger.info("Parallel execution of %s done in %.1fs", intent_names, elapsed)

    merged: dict = {"agent_outputs": outputs}
    if errors:
        merged["errors"] = errors
    return merged


def _build_deterministic_summary(state: AgentState) -> str | None:
    """Try to build a summary without LLM from structured agent outputs.

    Returns None if the outputs are too complex for deterministic summary.
    """
    intent = state.get("intent", "")
    agent_outputs = state.get("agent_outputs", [])
    errors = state.get("errors", [])

    parts: list[str] = []

    # Extract structured outputs
    for out in agent_outputs:
        agent = out.get("agent", "")
        status = out.get("status", "")
        output = out.get("output", "")

        if agent == "orchestrator":
            continue

        if status == "error":
            parts.append(f"- {agent} 模块暂时不可用，请稍后重试")
            continue

        if agent == "teaching_design" and status == "success":
            continue  # teaching_plan card shown directly, no summary line
        elif agent == "resource" and status == "skipped":
            parts.append(f"- 资源推荐：{output}")
            continue
        elif agent == "resource" and status == "success":
            if intent in ("lesson_plan", "find_resource", "generate_exam", "lesson_pipeline", "parallel"):
                res_count = len(state.get("resources", []))
                parts.append(f"- 资源推荐：为您找到 {res_count} 个相关教学资源")
        elif agent == "question" and status == "success":
            if intent in ("generate_exam", "lesson_pipeline", "parallel"):
                qs = state.get("question_set")
                if qs:
                    q_count = len(qs.get("questions", []))
                    total = qs.get("total_score", 0)
                    parts.append(f"- 智能出题：生成了 {q_count} 道题目，总分 {total} 分")
        elif agent == "grading":
            gr = state.get("grading_result")
            if gr:
                acc = gr.get("accuracy_rate", 0)
                parts.append(f"- 批改结果：正确率 {acc:.0%}")
        elif agent == "analytics":
            parts.append(f"- 学情分析：{output}")

    if errors:
        for err in errors:
            a = err.get("agent", "未知")
            parts.append(f"- {a} 执行出错，请稍后重试")

    if not parts:
        return None

    return "已为您完成以下任务：\n" + "\n".join(parts)


async def aggregate_results(state: AgentState) -> dict:
    """Node: summarise all agent outputs into a user-friendly response.

    Uses deterministic summary for structured outputs (fast path, no LLM call).
    Falls back to LLM summarisation for complex/ambiguous outputs.
    """
    user_message = state.get("user_message", "")
    agent_outputs = state.get("agent_outputs", [])
    errors = state.get("errors", [])

    # Fast path: deterministic summary (saves 2-5s LLM call)
    summary = _build_deterministic_summary(state)

    if summary is None:
        # Slow path: LLM summarisation for complex outputs
        llm = get_llm(temperature=0.3)
        outputs_text = json.dumps(agent_outputs, ensure_ascii=False, default=str)
        if errors:
            outputs_text += f"\n\n错误信息: {json.dumps(errors, ensure_ascii=False, default=str)}"

        prompt = AGGREGATION_PROMPT.format_messages(
            user_message=user_message,
            agent_outputs=outputs_text,
        )
        response = await llm.ainvoke(prompt)
        summary = response.content

    # Extract plan_id for session status tracking
    teaching_plan = state.get("teaching_plan")
    last_plan_id = ""
    if isinstance(teaching_plan, dict):
        last_plan_id = teaching_plan.get("plan_id", "")

    # Save session status: complete
    session_id = state.get("session_id", "")
    intent = state.get("intent", "")
    agents_done = list({o.get("agent", "") for o in agent_outputs if o.get("agent")})
    await _save_session_status(
        session_id, "completed", intent=intent,
        agents_done=agents_done, last_plan_id=last_plan_id,
    )

    # Persist dialogue messages to Redis for cross-turn continuity
    new_messages = [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": summary},
    ]
    teacher_id = state.get("teacher_id", "")
    if teacher_id and session_id:
        try:
            existing_messages = state.get("messages", [])
            all_messages = list(existing_messages) + new_messages
            await memory_service.save_dialogue_messages(teacher_id, session_id, all_messages)
        except Exception:
            logger.debug("Failed to persist dialogue messages (non-fatal)")

    return {
        "messages": new_messages,
        "agent_outputs": [{"agent": "orchestrator", "action": "aggregate", "summary": summary}],
    }


async def chat_node(state: AgentState) -> dict:
    """Handle general chat intent with LLM directly."""
    llm = get_llm(temperature=0.7)
    user_message = state.get("user_message", "")
    memory_context = state.get("memory_context", "")

    system_msg = (
        "你是智教灵犀，一个高校备课辅助系统。请用中文与教师自然对话。"
        "你可以帮助教师进行教学设计、查找资源、出题、批改作业和学情分析。\n"
    )
    if memory_context:
        system_msg += f"\n历史上下文：\n{memory_context}\n"

    messages = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_message},
    ]
    response = await llm.ainvoke(messages)

    # Save session status: complete
    session_id = state.get("session_id", "")
    await _save_session_status(session_id, "completed", intent="chat", agents_done=["chat"])

    # Persist dialogue messages for cross-turn continuity
    new_messages = [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": response.content},
    ]
    teacher_id = state.get("teacher_id", "")
    if teacher_id and session_id:
        try:
            existing_messages = state.get("messages", [])
            all_messages = list(existing_messages) + new_messages
            await memory_service.save_dialogue_messages(teacher_id, session_id, all_messages)
        except Exception:
            logger.debug("Failed to persist dialogue messages (non-fatal)")

    return {
        "messages": new_messages,
        "agent_outputs": [{"agent": "chat", "output": response.content}],
        "current_agent": "chat",
    }


# ── Parallel node: Resource + Question ───────────────────────


async def resource_question_parallel(state: AgentState) -> dict:
    """Run Resource Agent and Question Agent concurrently after teaching_design.

    Both agents read from the same state (including teaching_plan).
    Results are merged: resources list, question_set, and agent_outputs are combined.
    """
    safe_resource = _safe_node("resource", resource_node)
    safe_question = _safe_node("question", question_node)

    t0 = time.time()
    resource_result, question_result = await asyncio.gather(
        safe_resource(state),
        safe_question(state),
    )
    elapsed = time.time() - t0

    # Merge results
    merged: dict = {}
    merged["current_agent"] = "resource_question"

    # Combine list fields (agent_outputs, errors, resources)
    merged["agent_outputs"] = (
        resource_result.get("agent_outputs", [])
        + question_result.get("agent_outputs", [])
    )
    merged["errors"] = (
        resource_result.get("errors", [])
        + question_result.get("errors", [])
    )
    merged["resources"] = resource_result.get("resources", [])

    # Pass through non-list fields
    if resource_result.get("teaching_plan"):
        merged["teaching_plan"] = resource_result["teaching_plan"]
    if question_result.get("question_set"):
        merged["question_set"] = question_result["question_set"]

    logger.info(
        "Parallel execution done in %.1fs: %d resources, question_set=%s",
        elapsed,
        len(merged["resources"]),
        "yes" if merged.get("question_set") else "no",
    )
    return merged


# ── Routing functions ────────────────────────────────────────


def route_by_intent(state: AgentState) -> str:
    """Conditional edge: route to the appropriate agent node based on intent."""
    intent = state.get("intent", "chat")
    route_map = {
        "lesson_plan": "teaching_design",
        "lesson_pipeline": "prepare_context",
        "find_resource": "resource",
        "generate_exam": "question",
        "grade_assignment": "grading",
        "class_analytics": "analytics",
        "chat": "chat",
        "clarify": "clarify",
        "parallel": "parallel_execute",
    }
    return route_map.get(intent, "chat")


def _route_to_agent(state: AgentState) -> str:
    """Route from prepare_context to the actual agent node."""
    intent = state.get("intent", "chat")
    route_map = {
        "lesson_plan": "teaching_design",
        "lesson_pipeline": "teaching_design",
        "find_resource": "resource",
        "generate_exam": "question",
        "grade_assignment": "grading",
        "class_analytics": "analytics",
    }
    return route_map.get(intent, "teaching_design")


def _route_after_teaching_design(state: AgentState) -> str:
    """Route after teaching_design: pipeline → resource_question_parallel, else aggregate."""
    if state.get("intent") == "lesson_pipeline":
        return "resource_question_parallel"
    return "aggregate"


# ── Graph builders ────────────────────────────────────────────


def build_echo_graph() -> StateGraph:
    """Build the minimal START -> echo_node -> END graph (kept for P0 tests)."""
    async def echo_node(state: AgentState) -> dict:
        """Read user_message, call LLM, return reply in messages."""
        llm = get_llm(temperature=0.7)
        user_message = state["user_message"]
        response = await llm.ainvoke(user_message)
        return {
            "messages": [
                {"role": "user", "content": user_message},
                {"role": "assistant", "content": response.content},
            ],
            "agent_outputs": [
                {"agent": "echo", "output": response.content},
            ],
        }

    graph = StateGraph(AgentState)
    graph.add_node("echo", echo_node)
    graph.set_entry_point("echo")
    graph.add_edge("echo", END)
    return graph


def build_orchestrator_graph() -> StateGraph:
    """Build the full orchestrator workflow.

    Flow:
        START -> load_memory -> identify_intent
            +-- task intents -> prepare_context -> agent -> aggregate -> END
            +-- chat -> chat_node -> END
            +-- clarify -> clarify_node -> END
            +-- parallel -> parallel_execute -> aggregate -> END
    """
    graph = StateGraph(AgentState)

    # Nodes (with error-safe wrappers for agent nodes)
    graph.add_node("load_memory", load_memory)
    graph.add_node("identify_intent", identify_intent)
    graph.add_node("prepare_context", prepare_context)
    graph.add_node("teaching_design", _safe_node("teaching_design", teaching_design_node))
    graph.add_node("resource", _safe_node("resource", resource_node))
    graph.add_node("question", _safe_node("question", question_node))
    graph.add_node("grading", _safe_node("grading", grading_node))
    graph.add_node("analytics", _safe_node("analytics", analytics_node))
    graph.add_node("chat", chat_node)
    graph.add_node("clarify", clarify_node)
    graph.add_node("parallel_execute", parallel_execute)
    graph.add_node("resource_question_parallel", resource_question_parallel)
    graph.add_node("aggregate", aggregate_results)

    # Edges
    graph.set_entry_point("load_memory")
    graph.add_edge("load_memory", "identify_intent")

    # Stage 1: route from identify_intent
    # Task intents → prepare_context; chat/clarify/parallel → direct
    graph.add_conditional_edges(
        "identify_intent",
        route_by_intent,
        {
            "teaching_design": "prepare_context",
            "resource": "prepare_context",
            "question": "prepare_context",
            "grading": "prepare_context",
            "analytics": "prepare_context",
            "prepare_context": "prepare_context",
            "chat": "chat",
            "clarify": "clarify",
            "parallel_execute": "parallel_execute",
        },
    )

    # Stage 2: route from prepare_context to actual agent
    graph.add_conditional_edges(
        "prepare_context",
        _route_to_agent,
        {
            "teaching_design": "teaching_design",
            "resource": "resource",
            "question": "question",
            "grading": "grading",
            "analytics": "analytics",
        },
    )

    # teaching_design: conditional — lesson_pipeline goes to resource_question_parallel
    graph.add_conditional_edges("teaching_design", _route_after_teaching_design, {
        "resource_question_parallel": "resource_question_parallel",
        "aggregate": "aggregate",
    })
    graph.add_edge("resource_question_parallel", "aggregate")

    # Other task agents -> aggregate -> END
    for node in ("resource", "question", "grading", "analytics"):
        graph.add_edge(node, "aggregate")
    graph.add_edge("aggregate", END)

    # Chat and clarify go directly to END
    graph.add_edge("chat", END)
    graph.add_edge("clarify", END)

    # Parallel execute → aggregate → END
    graph.add_edge("parallel_execute", "aggregate")

    return graph


# ── Explicit pipeline orchestration (no LLM intent classification) ──


def build_orchestration_graph(pipeline: list[str] | None = None) -> StateGraph:
    """Build an explicit multi-agent pipeline graph.

    Instead of LLM-based intent classification, the caller specifies which
    agents to run in order via the `pipeline` parameter.

    Args:
        pipeline: list of agent names to run, e.g. ["teaching_design", "question"].
            If None, runs all agents sequentially.

    Flow: load_memory → agent1 → agent2 → ... → aggregate → END
    """
    from src.agents.state import OrchestrationState

    valid_agents = {
        "teaching_design": _safe_node("teaching_design", teaching_design_node),
        "resource": _safe_node("resource", resource_node),
        "question": _safe_node("question", question_node),
        "grading": _safe_node("grading", grading_node),
        "analytics": _safe_node("analytics", analytics_node),
    }

    if pipeline is None:
        pipeline = ["teaching_design", "resource", "question"]

    # Filter to valid agent names
    pipeline = [a for a in pipeline if a in valid_agents]
    if not pipeline:
        pipeline = ["teaching_design"]

    graph = StateGraph(OrchestrationState)
    graph.add_node("load_memory", load_memory)
    for agent_name in pipeline:
        graph.add_node(agent_name, valid_agents[agent_name])
    graph.add_node("aggregate", aggregate_results)

    # Chain: load_memory → first → second → ... → aggregate → END
    graph.set_entry_point("load_memory")
    prev = "load_memory"
    for agent_name in pipeline:
        graph.add_edge(prev, agent_name)
        prev = agent_name
    graph.add_edge(prev, "aggregate")
    graph.add_edge("aggregate", END)

    return graph


# Pre-compiled runnables
echo_workflow = build_echo_graph().compile()
orchestrator_workflow = build_orchestrator_graph().compile()
