"""Question Agent: generate exam questions based on teaching plan and knowledge points."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.llm import get_llm
from src.agents.state import AgentState
from src.agents.tools.neo4j_tools import get_knowledge_details
from src.services.analytics_cache_service import get_latest_analytics
from src.models.question import (
    CognitiveDistribution,
    Difficulty,
    DifficultyDistribution,
    ExamPreset,
    ExamTemplate,
    Question,
    QuestionGenerationConfig,
    QuestionOutlineItem,
    QuestionSet,
    QuestionType,
    QuestionTypeDistribution,
    QuestionValidation,
    SubjectiveRubric,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Prompt ───────────────────────────────────────────────────

QUESTION_GENERATION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位高校试题命制专家，擅长根据教学目标和知识点生成高质量的考试题目。

## 课程：{course_name}
## 章节：{chapter}
## 知识点详情：
{knowledge_details}

## 教学目标：
{objectives}

## 出题要求：
- 题目数量：{question_count}
- 题型分布：{question_type_dist}
- 难度分布：{difficulty_dist}
- 布隆姆认知层次要求：{bloom_levels}

## 每道题必须包含以下字段，严格按 JSON 数组输出，不要添加 JSON 之外的文字：
[
  {{
    "question_id": "Q001",
    "type": "choice|fill|short_answer|essay",
    "difficulty": "easy|medium|hard",
    "bloom_level": "remember|understand|apply|analyze|evaluate|create",
    "knowledge_point_ids": ["TP004"],
    "stem": "题干",
    "options": ["A. xxx", "B. xxx", "C. xxx", "D. xxx"],
    "answer": "标准答案",
    "explanation": "答案解析",
    "score": 10
  }}
]

## 质量要求：
1. 题干表述清晰无歧义
2. 选择题干扰项要有合理性，选项不少于4个
3. 填空题用____标记空位
4. 主观题答案要详细，包含评分要点
5. 尽量覆盖所有要求的知识点
6. 难度梯度合理
7. options 仅选择题填写，其他题型留空数组
8. 每道题增加 "source_chunk_ids" 字段，标注你参考的教材片段编号（即参考内容中方括号[]内的ID）。如果该题来自通用知识，填 ["general_knowledge"]

## 绝对要求：
- 直接输出 JSON 数组，不要输出任何解释、说明或 markdown 标记
- 即使信息不够充分，也必须根据已有主题自行拟题并输出合法 JSON
"""),
    ("human", "请根据以上要求生成 {question_count} 道题目，直接输出 JSON 数组。"),
])


# ── Question reflection prompt (4.D) ────────────────────────

QUESTION_REFLECTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位试题质量审查专家。请对以下题目进行质量审查。

## 待审查题目：
{questions_json}

## 审查维度：
1. traceable: 题目是否可追溯到知识点？题干是否明确考查目标知识？
2. distractors_ok: （选择题）干扰项是否合理？是否有明显漏洞？
3. leak_risk: 题干或选项是否直接暴露答案？
4. difficulty_ok: 标注难度是否与题目实际难度匹配？

## 输出要求：
对每道题输出审查结果，严格按 JSON 数组格式输出：
[
  {{
    "question_id": "Q001",
    "passed": true,
    "issues": []
  }},
  {{
    "question_id": "Q002",
    "passed": false,
    "issues": ["干扰项B与正确答案过于相似", "难度标注偏低"]
  }}
]

不要输出 JSON 之外的任何文字。"""),
    ("human", "请审查以上题目。"),
])


# ── JSON parsing ─────────────────────────────────────────────


def _parse_questions_json(raw: str) -> list[dict] | None:
    """Extract and parse question list JSON from LLM output."""
    text = raw.strip()

    def _extract_list(obj: Any) -> list[dict] | None:
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict):
            for key in ("questions", "data", "items"):
                if key in obj and isinstance(obj[key], list):
                    return obj[key]
        return None

    # Attempt 0: extract fenced code block anywhere in text
    fence_match = re.search(r"```\w*\s*\n([\s\S]*?)\n\s*```", text)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1).strip())
            result = _extract_list(parsed)
            if result is not None:
                return result
        except json.JSONDecodeError:
            pass

    # Attempt 1: direct parse
    try:
        parsed = json.loads(text)
        result = _extract_list(parsed)
        if result is not None:
            return result
    except json.JSONDecodeError:
        pass

    # Attempt 2: extract first [ ... last ]
    first_bracket = text.find("[")
    last_bracket = text.rfind("]")
    if first_bracket != -1 and last_bracket > first_bracket:
        try:
            parsed = json.loads(text[first_bracket : last_bracket + 1])
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass

    # Attempt 3: extract first { ... last } and look for list keys
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        try:
            parsed = json.loads(text[first_brace : last_brace + 1])
            result = _extract_list(parsed)
            if result is not None:
                return result
        except json.JSONDecodeError:
            pass

    logger.warning("Failed to parse questions JSON: %s", raw[:200])
    return None


# ── Validation ───────────────────────────────────────────────


def _legacy_validate(questions: list[Question]) -> list[str]:
    """Validate generated questions and return list of warning messages (legacy)."""
    warnings: list[str] = []
    for q in questions:
        if q.type == QuestionType.CHOICE and len(q.options) < 2:
            warnings.append(f"{q.question_id}: 选择题选项不足")
        if not q.stem.strip():
            warnings.append(f"{q.question_id}: 题干为空")
        if not q.answer.strip():
            warnings.append(f"{q.question_id}: 答案为空")
    return warnings


# Keep backward compat for existing callers
validate_questions = _legacy_validate


# ── Question reflection (4.D) ────────────────────────────────


async def reflect_questions(
    questions: list[Question],
    available_chunk_ids: set[str] | None = None,
) -> list[Question]:
    """Review generated questions for quality issues. Mark problematic ones.

    Args:
        questions: List of Question models to review.
        available_chunk_ids: Valid chunk IDs from RAG retrieval (for source verification).

    Returns:
        Updated questions with needs_regeneration and reflection_issues set.
    """
    if not questions:
        return questions

    q_dicts = []
    for q in questions:
        qd = {"question_id": q.question_id, "type": q.type.value, "difficulty": q.difficulty.value,
              "stem": q.stem, "options": q.options, "answer": q.answer}
        q_dicts.append(qd)

    llm = get_llm(task_type="reflection")
    prompt = QUESTION_REFLECTION_PROMPT.format_messages(
        questions_json=json.dumps(q_dicts, ensure_ascii=False, indent=2),
    )

    try:
        response = await llm.ainvoke(prompt)
        results = _parse_questions_json(response.content)
    except Exception:
        logger.debug("Question reflection LLM call failed, skipping")
        return questions

    if results is None:
        return questions

    # Build lookup
    issue_map: dict[str, dict] = {}
    for r in results:
        if isinstance(r, dict) and "question_id" in r:
            issue_map[r["question_id"]] = r

    for q in questions:
        review = issue_map.get(q.question_id, {})
        issues: list[str] = review.get("issues", []) if not review.get("passed", True) else []

        # Source attribution verification
        if available_chunk_ids and q.source_chunk_ids:
            invalid_ids = [
                sid for sid in q.source_chunk_ids
                if sid != "general_knowledge" and sid not in available_chunk_ids
            ]
            if invalid_ids:
                issues.append(f"source_chunk_ids 不存在: {', '.join(invalid_ids)}")

        if issues:
            q.needs_regeneration = True
            q.reflection_issues = "; ".join(issues)

    flagged = sum(1 for q in questions if q.needs_regeneration)
    logger.info("Question reflection: %d/%d flagged", flagged, len(questions))
    return questions


# ── Adaptive difficulty (4.E) ────────────────────────────────


def _adjust_difficulty_from_analytics(
    current_dist: DifficultyDistribution,
    weak_ratio: float,
) -> DifficultyDistribution:
    """Adjust difficulty distribution based on student performance.

    Args:
        current_dist: Current difficulty distribution.
        weak_ratio: Ratio of weak knowledge points (0-1).

    Returns:
        Adjusted DifficultyDistribution.
    """
    if weak_ratio > 0.5:
        return DifficultyDistribution(easy=0.5, medium=0.4, hard=0.1)
    elif weak_ratio == 0:
        return DifficultyDistribution(easy=0.15, medium=0.45, hard=0.4)
    return current_dist


# ── Helper: build config from state ──────────────────────────


def _build_config(state: AgentState) -> tuple[QuestionGenerationConfig, bool]:
    """Build QuestionGenerationConfig from state intent params or defaults.

    Returns:
        Tuple of (config, user_specified_types) where user_specified_types
        indicates if the user explicitly specified question type distribution.
    """
    intent_params = {}
    for out in state.get("agent_outputs", []):
        if out.get("agent") == "orchestrator" and out.get("action") == "identify_intent":
            intent_params = out.get("params", {})
            break

    count = intent_params.get("question_count", 10)
    if isinstance(count, str):
        try:
            count = int(count)
        except ValueError:
            count = 10

    # Check for user-specified question_types from intent params
    question_types = intent_params.get("question_types", {})
    user_specified = bool(question_types and isinstance(question_types, dict))

    config = QuestionGenerationConfig(question_count=min(max(count, 1), 50))

    if user_specified:
        # Override count and type_dist from user specification
        total = sum(int(v) for v in question_types.values() if isinstance(v, (int, float)))
        if total > 0:
            config.question_count = min(max(total, 1), 50)
            config.type_dist = QuestionTypeDistribution(
                choice=int(question_types.get("choice", 0)) / total,
                fill=int(question_types.get("fill", 0)) / total,
                true_false=int(question_types.get("true_false", 0)) / total,
                short_answer=int(question_types.get("short_answer", 0)) / total,
                essay=int(question_types.get("essay", 0)) / total,
            )
            logger.info(
                "User-specified question types: %s (total=%d)",
                question_types, total,
            )

    return config, user_specified


# ── Node function (LangGraph) ────────────────────────────────


async def question_node(
    state: AgentState, config: RunnableConfig | None = None,
) -> dict:
    """LangGraph node: generate a set of exam questions.

    Reads from state:
        teaching_plan, course_id, user_message

    Writes to state:
        question_set, current_agent, agent_outputs, errors
    """
    teaching_plan = state.get("teaching_plan") or state.get("session_last_plan")
    user_message = state.get("user_message", "")
    course_id = state.get("course_id", "")

    # Lecture context from state
    lecture_title = state.get("lecture_title", "")
    teacher_topics = state.get("teacher_topics") or []
    matched_topic_ids = state.get("matched_topic_ids") or []
    reference_content = state.get("reference_content", "")

    # Extract knowledge points and objectives from teaching plan or user message
    if teaching_plan:
        kp_ids = teaching_plan.get("knowledge_points", [])
        chapter = lecture_title or teaching_plan.get("lecture_title", "") or teaching_plan.get("chapter", "")
        course_name = teaching_plan.get("topic", "") or "未知课程"
        objectives = teaching_plan.get("objectives", [])
    else:
        # Direct generate_exam intent without prior teaching_plan
        kp_ids = []
        chapter = lecture_title or ""
        course_name = "未知课程"
        objectives = []

    # Build generation config
    config, user_specified_types = _build_config(state)

    # Load analytics feedback: boost weak knowledge points
    feedback_hint = ""
    class_id = state.get("class_id", "")
    feedback = await get_latest_analytics(course_id, class_id=class_id)
    if feedback and feedback.get("weak_points"):
        weak_kp_ids = [wp["topic_id"] for wp in feedback["weak_points"]]
        # Merge weak kp_ids into the question pool (dedup)
        for wid in weak_kp_ids:
            if wid not in kp_ids:
                kp_ids.append(wid)
        weak_str = "、".join(
            f"{wp['title']}(得分率{wp['avg_score_rate']:.0%})"
            for wp in feedback["weak_points"]
        )
        feedback_hint = (
            f"\n\n## 学情反馈（请增加以下薄弱知识点的出题比例）：\n{weak_str}"
        )
        logger.info("Question feedback: boosting %d weak kp_ids", len(weak_kp_ids))

        # Adaptive difficulty (4.E) — adjust based on weak ratio
        weak_ratio = len(weak_kp_ids) / max(len(kp_ids), 1)
        config.difficulty_dist = _adjust_difficulty_from_analytics(
            config.difficulty_dist, weak_ratio,
        )
        logger.info(
            "Adaptive difficulty: weak_ratio=%.2f, dist=easy=%.0f%%/medium=%.0f%%/hard=%.0f%%",
            weak_ratio,
            config.difficulty_dist.easy * 100,
            config.difficulty_dist.medium * 100,
            config.difficulty_dist.hard * 100,
        )

    # Fetch knowledge point details from Neo4j (prefer shared state)
    knowledge_titles_from_state = state.get("knowledge_titles") or []
    kp_details: list[dict] = []
    if knowledge_titles_from_state and kp_ids:
        # Use knowledge_titles from state, filtered to current kp_ids
        kp_id_set = set(kp_ids)
        kp_details = [kt for kt in knowledge_titles_from_state if kt.get("topic_id") in kp_id_set]
        # If state doesn't cover all kp_ids, fetch the missing ones
        covered = {kt.get("topic_id") for kt in kp_details}
        missing = [kid for kid in kp_ids if kid not in covered]
        if missing:
            try:
                extra = await get_knowledge_details(missing)
                kp_details.extend(extra)
            except Exception:
                logger.debug("Failed to fetch missing knowledge details from Neo4j")
        logger.info("Knowledge titles: %d from state, %d fetched", len(covered & kp_id_set), len(kp_details) - len(covered & kp_id_set))
    elif kp_ids:
        try:
            kp_details = await get_knowledge_details(kp_ids)
        except Exception:
            logger.exception("Failed to fetch knowledge details")

    # Retrieve RAG content as structured chunks for source attribution
    rag_chunks: list[dict] = []
    available_chunk_ids: set[str] = set()
    if not reference_content and (teacher_topics or matched_topic_ids):
        try:
            from src.services.rag_service import retrieve_chunks_for_topics
            rag_chunks = await retrieve_chunks_for_topics(
                teacher_topics, matched_topic_ids, course_id,
            )
            available_chunk_ids = {
                c["chunk_id"] for c in rag_chunks if c.get("chunk_id")
            }
            # Build numbered reference content with chunk_ids
            ref_lines = [
                f"[{c.get('chunk_id', 'unknown')}] {c['text']}"
                for c in rag_chunks
            ]
            reference_content = "\n\n---\n\n".join(ref_lines)
        except Exception:
            logger.debug("RAG retrieval failed for question context")

    # If no kp_details, derive context from user message
    knowledge_details_text = "暂无详细知识点信息"
    if kp_details:
        knowledge_details_text = json.dumps(kp_details, ensure_ascii=False, indent=2)
    elif user_message:
        knowledge_details_text = f"教师描述: {user_message}"
    if reference_content:
        knowledge_details_text += f"\n\n## 参考教材内容：\n{reference_content[:2000]}"
    knowledge_details_text += feedback_hint

    from src.utils.text_utils import truncate_with_warning
    knowledge_details_text = truncate_with_warning(knowledge_details_text, 4000, "knowledge_details_text")

    objectives_text = "暂无教学目标"
    if objectives:
        objectives_text = json.dumps(objectives, ensure_ascii=False, indent=2)

    type_dist_text = (
        f"选择题 {config.type_dist.choice:.0%}，"
        f"填空题 {config.type_dist.fill:.0%}，"
        f"简答题 {config.type_dist.short_answer:.0%}，"
        f"论述题 {config.type_dist.essay:.0%}"
    )
    diff_dist_text = (
        f"易 {config.difficulty_dist.easy:.0%}，"
        f"中 {config.difficulty_dist.medium:.0%}，"
        f"难 {config.difficulty_dist.hard:.0%}"
    )
    bloom_text = "、".join(config.bloom_levels)

    # Call LLM
    llm = get_llm(temperature=0.5, timeout=_QUESTION_LLM_TIMEOUT, max_retries=_QUESTION_LLM_MAX_RETRIES)
    prompt = QUESTION_GENERATION_PROMPT.format_messages(
        course_name=course_name,
        chapter=chapter,
        knowledge_details=knowledge_details_text,
        objectives=objectives_text,
        question_count=config.question_count,
        question_type_dist=type_dist_text,
        difficulty_dist=diff_dist_text,
        bloom_levels=bloom_text,
    )

    try:
        response = await llm.ainvoke(prompt)
    except Exception as exc:
        logger.exception("LLM call failed in question_node")
        return {
            "current_agent": "question",
            "errors": [{"agent": "question", "error": f"LLM 调用失败: {exc}"}],
            "agent_outputs": [{"agent": "question", "status": "error", "output": "出题失败，请重试"}],
        }

    raw_questions = _parse_questions_json(response.content)
    if raw_questions is None:
        return {
            "current_agent": "question",
            "errors": [{"agent": "question", "error": "题目 JSON 解析失败", "raw": response.content[:500]}],
            "agent_outputs": [{"agent": "question", "status": "error", "output": "出题格式异常，请重试"}],
        }

    # Build chunk_id → text lookup for source attribution
    chunk_text_map: dict[str, str] = {
        c["chunk_id"]: c["text"] for c in rag_chunks if c.get("chunk_id")
    }

    # Parse into Question models with tolerance
    questions: list[Question] = []
    for i, qd in enumerate(raw_questions):
        try:
            # Extract source_chunk_ids from LLM output
            raw_src_ids = qd.get("source_chunk_ids", [])
            if not isinstance(raw_src_ids, list):
                raw_src_ids = []
            src_texts = [
                chunk_text_map[sid]
                for sid in raw_src_ids
                if sid in chunk_text_map
            ]

            q = Question(
                question_id=qd.get("question_id", f"Q{i+1:03d}"),
                type=qd.get("type", "choice"),
                difficulty=qd.get("difficulty", "medium"),
                bloom_level=qd.get("bloom_level", "understand"),
                knowledge_point_ids=qd.get("knowledge_point_ids", kp_ids[:1]),
                stem=qd.get("stem", ""),
                options=qd.get("options", []),
                answer=qd.get("answer", ""),
                explanation=qd.get("explanation", ""),
                score=qd.get("score", 10),
                source_chunk_ids=raw_src_ids,
                source_chunks_text=src_texts,
            )
            questions.append(q)
        except Exception:
            logger.warning("Skipping invalid question at index %d", i)

    if not questions:
        return {
            "current_agent": "question",
            "errors": [{"agent": "question", "error": "所有题目解析失败"}],
            "agent_outputs": [{"agent": "question", "status": "error", "output": "出题失败"}],
        }

    # Validate
    warnings = validate_questions(questions)
    if warnings:
        logger.warning("Question validation warnings: %s", warnings)

    # Reflection review (4.D) — consistent with sub-graph validate_node
    if questions and len(questions) >= 2:
        try:
            questions = await reflect_questions(questions, available_chunk_ids or None)
            flagged = sum(1 for q in questions if q.needs_regeneration)
            if flagged:
                logger.info("Question reflection: %d/%d flagged", flagged, len(questions))
        except Exception:
            logger.debug("Question reflection failed in question_node, continuing")

    # Build QuestionSet
    qset_id = uuid.uuid4().hex[:16]
    qset = QuestionSet(
        question_set_id=qset_id,
        course_id=course_id,
        chapter=chapter or lecture_title,
        knowledge_point_ids=kp_ids,
        questions=questions,
        config=config,
    )
    qset.compute_total_score()
    if kp_ids:
        qset.compute_coverage(kp_ids)

    # Save draft to Redis for later confirmation
    draft_id = ""
    teacher_id = state.get("teacher_id", "")
    if teacher_id and questions:
        try:
            from src.services.question_bank_service import save_draft

            draft_id = await save_draft(
                teacher_id=teacher_id,
                questions=[q.model_dump() for q in questions],
                course_id=course_id,
                outline=[],
            )
            logger.info("Question draft saved: %s", draft_id)
        except Exception:
            logger.debug("Failed to save question draft (non-fatal)")

    # Summary
    type_counts: dict[str, int] = {}
    for q in questions:
        type_counts[q.type.value] = type_counts.get(q.type.value, 0) + 1
    type_summary = "、".join(f"{t} {c}题" for t, c in type_counts.items())

    summary = (
        f"已生成 {len(questions)} 道题目（{type_summary}），"
        f"总分 {qset.total_score} 分"
    )
    if kp_ids:
        summary += f"，知识点覆盖率 {qset.coverage_rate:.0%}"

    if not user_specified_types:
        summary += "\n\n已按默认配置生成。如需调整题型分布，可告诉我具体需求，例如「5道选择题、3道填空题、2道简答题」。"

    qset_dict = qset.model_dump()
    if draft_id:
        qset_dict["draft_id"] = draft_id

    return {
        "question_set": qset_dict,
        "current_agent": "question",
        "agent_outputs": [
            {
                "agent": "question",
                "status": "success",
                "question_set_id": qset_id,
                "question_count": len(questions),
                "total_score": qset.total_score,
                "coverage_rate": qset.coverage_rate,
                "output": summary,
            }
        ],
    }


# ── Template-aware prompt ────────────────────────────────────

TEMPLATE_QUESTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位高校试题命制专家，擅长根据教学目标和知识点生成高质量的考试题目。

## 课程：{course_name}
## 章节：{chapter}
## 知识点详情：
{knowledge_details}

## 出题要求（按模板精确生成）：
{template_requirements}

## 难度分布：{difficulty_dist}

## 每道题必须包含以下字段，严格按 JSON 数组输出，不要添加 JSON 之外的文字：
[
  {{
    "question_id": "Q001",
    "type": "choice|fill|true_false|short_answer|essay",
    "difficulty": "easy|medium|hard",
    "bloom_level": "remember|understand|apply|analyze|evaluate|create",
    "knowledge_point_ids": ["TP004"],
    "knowledge_point": "TP004",
    "knowledge_point_name": "知识点名称",
    "stem": "题干",
    "options": ["A. xxx", "B. xxx", "C. xxx", "D. xxx"],
    "answer": "标准答案",
    "explanation": "答案解析",
    "score": 10,
    "source_chunk_ids": ["chunk_xxx"]
  }}
]

## 重要：knowledge_point 和 knowledge_point_name 字段必填！
- knowledge_point: 该题对应的主要知识点 ID（如 TP004）
- knowledge_point_name: 该知识点的中文名称（如"工程伦理基本概念"）

## 题型注意事项：
1. 选择题(choice)：选项不少于4个，答案为选项字母
2. 填空题(fill)：题干中用____标记空位，答案为填入内容
3. 判断题(true_false)：options 固定为 ["正确", "错误"]，答案为 "正确" 或 "错误"
4. 简答题(short_answer)：答案包含评分要点
5. 论述题(essay)：答案详细，包含评分维度
6. 非选择题和非判断题的 options 留空数组
7. 每道题增加 "source_chunk_ids" 字段，标注你参考的教材片段编号（即参考内容中方括号[]内的ID）。如果该题来自通用知识，填 ["general_knowledge"]

## 绝对要求：
- 直接输出 JSON 数组，不要输出任何解释、说明或 markdown 标记
- 即使信息不够充分，也必须根据已有主题自行拟题并输出合法 JSON
"""),
    ("human", "出题主题/要求：{user_context}\n\n请严格按照以上模板要求生成题目，直接输出 JSON 数组。"),
])


def _build_template_requirements(template: ExamTemplate) -> str:
    """Build human-readable template requirement string."""
    parts: list[str] = []
    if template.choice_count > 0:
        parts.append(f"选择题 {template.choice_count} 道，每道 {template.choice_score} 分")
    if template.fill_count > 0:
        parts.append(f"填空题 {template.fill_count} 道，每道 {template.fill_score} 分")
    if template.true_false_count > 0:
        parts.append(f"判断题 {template.true_false_count} 道，每道 {template.true_false_score} 分")
    if template.short_answer_count > 0:
        parts.append(f"简答题 {template.short_answer_count} 道，每道 {template.short_answer_score} 分")
    if template.essay_count > 0:
        parts.append(f"论述题 {template.essay_count} 道，每道 {template.essay_score} 分")
    if not parts:
        return "自由出题 10 道"
    return "；".join(parts) + f"。总计 {template.total_count} 道，满分 {template.total_score} 分"


# ── Independent sub-graph ────────────────────────────────────


def build_question_graph() -> StateGraph:
    """Build an independent question generation sub-graph.

    Flow: load_knowledge → generate_questions → validate → END
    """
    from src.agents.state import QuestionState

    async def load_knowledge_node(state: QuestionState) -> dict:
        """Load knowledge details from Neo4j and analytics feedback."""
        teaching_plan = state.get("teaching_plan") or state.get("session_last_plan") or {}
        course_id = state.get("course_id", "")
        kp_ids: list[str] = teaching_plan.get("knowledge_points", [])

        # Load analytics feedback
        feedback_hint = ""
        class_id = state.get("class_id", "")
        feedback = await get_latest_analytics(course_id, class_id=class_id)
        if feedback and feedback.get("weak_points"):
            weak_kp_ids = [wp["topic_id"] for wp in feedback["weak_points"]]
            for wid in weak_kp_ids:
                if wid not in kp_ids:
                    kp_ids.append(wid)
            weak_str = "、".join(
                f"{wp['title']}(得分率{wp['avg_score_rate']:.0%})"
                for wp in feedback["weak_points"]
            )
            feedback_hint = f"\n\n## 学情反馈：\n{weak_str}"

        # Fetch from Neo4j
        kp_details: list[dict] = []
        if kp_ids:
            try:
                kp_details = await get_knowledge_details(kp_ids)
            except Exception:
                logger.exception("Failed to fetch knowledge details")

        knowledge_text = "暂无详细知识点信息"
        if kp_details:
            knowledge_text = json.dumps(kp_details, ensure_ascii=False, indent=2)
        elif state.get("user_message"):
            knowledge_text = f"教师描述: {state['user_message']}"
        knowledge_text += feedback_hint

        return {"knowledge_details": [{"text": knowledge_text, "kp_ids": kp_ids}]}

    async def generate_questions_node(state: QuestionState) -> dict:
        """Generate questions using LLM with template-based counts."""
        teaching_plan = state.get("teaching_plan") or state.get("session_last_plan") or {}
        course_id = state.get("course_id", "")
        exam_template_dict = state.get("exam_template")
        lecture_title = state.get("lecture_title", "")
        teacher_topics = state.get("teacher_topics") or []
        matched_topic_ids = state.get("matched_topic_ids") or []
        reference_content = state.get("reference_content", "")

        # Parse template
        if exam_template_dict:
            template = ExamTemplate(**exam_template_dict)
        else:
            template = ExamTemplate(choice_count=5, fill_count=3, short_answer_count=2)

        course_name = teaching_plan.get("topic", "") or "未知课程"
        chapter = lecture_title or teaching_plan.get("lecture_title", "") or teaching_plan.get("chapter", "")

        # Knowledge details from previous node
        kd_list = state.get("knowledge_details", [])
        knowledge_text = kd_list[0]["text"] if kd_list else "暂无"
        kp_ids = kd_list[0].get("kp_ids", []) if kd_list else []

        # Retrieve RAG content as structured chunks for source attribution
        rag_chunks: list[dict] = []
        available_chunk_ids: set[str] = set()
        if not reference_content and (teacher_topics or matched_topic_ids):
            try:
                from src.services.rag_service import retrieve_chunks_for_topics
                rag_chunks = await retrieve_chunks_for_topics(
                    teacher_topics, matched_topic_ids, course_id,
                )
                available_chunk_ids = {
                    c["chunk_id"] for c in rag_chunks if c.get("chunk_id")
                }
                ref_lines = [
                    f"[{c.get('chunk_id', 'unknown')}] {c['text']}"
                    for c in rag_chunks
                ]
                reference_content = "\n\n---\n\n".join(ref_lines)
            except Exception:
                logger.debug("RAG retrieval failed for question sub-graph")
        if reference_content:
            knowledge_text += f"\n\n## 参考教材内容：\n{reference_content[:2000]}"

        template_req = _build_template_requirements(template)
        diff_text = "易 30%，中 50%，难 20%"

        # Build score map for later
        score_map = {
            "choice": template.choice_score,
            "fill": template.fill_score,
            "true_false": template.true_false_score,
            "short_answer": template.short_answer_score,
            "essay": template.essay_score,
        }

        user_context = state.get("user_message", "") or course_name
        llm = get_llm(temperature=0.5, timeout=_QUESTION_LLM_TIMEOUT, max_retries=_QUESTION_LLM_MAX_RETRIES)
        prompt = TEMPLATE_QUESTION_PROMPT.format_messages(
            course_name=course_name,
            chapter=chapter,
            knowledge_details=knowledge_text,
            template_requirements=template_req,
            difficulty_dist=diff_text,
            user_context=user_context,
        )

        try:
            response = await llm.ainvoke(prompt)
        except Exception as exc:
            logger.exception("LLM call failed in generate_questions_node")
            return {
                "errors": [{"agent": "question", "error": f"LLM 调用失败: {exc}"}],
                "agent_outputs": [{"agent": "question", "status": "error", "output": "出题失败"}],
            }

        raw_questions = _parse_questions_json(response.content)
        if raw_questions is None:
            return {
                "errors": [{"agent": "question", "error": "JSON 解析失败"}],
                "agent_outputs": [{"agent": "question", "status": "error", "output": "出题格式异常"}],
            }

        # Build chunk_id → text lookup for source attribution
        chunk_text_map: dict[str, str] = {
            c["chunk_id"]: c["text"] for c in rag_chunks if c.get("chunk_id")
        }

        questions: list[Question] = []
        for i, qd in enumerate(raw_questions):
            try:
                q_type = qd.get("type", "choice")
                # Extract source_chunk_ids from LLM output
                raw_src_ids = qd.get("source_chunk_ids", [])
                if not isinstance(raw_src_ids, list):
                    raw_src_ids = []
                src_texts = [
                    chunk_text_map[sid]
                    for sid in raw_src_ids
                    if sid in chunk_text_map
                ]
                q = Question(
                    question_id=qd.get("question_id", f"Q{i+1:03d}"),
                    type=q_type,
                    difficulty=qd.get("difficulty", "medium"),
                    bloom_level=qd.get("bloom_level", "understand"),
                    knowledge_point_ids=qd.get("knowledge_point_ids", kp_ids[:1]),
                    stem=qd.get("stem", ""),
                    options=qd.get("options", []),
                    answer=qd.get("answer", ""),
                    explanation=qd.get("explanation", ""),
                    score=qd.get("score", score_map.get(q_type, 10)),
                    source_chunk_ids=raw_src_ids,
                    source_chunks_text=src_texts,
                )
                questions.append(q)
            except Exception:
                logger.warning("Skipping invalid question at index %d", i)

        if not questions:
            return {
                "errors": [{"agent": "question", "error": "所有题目解析失败"}],
                "agent_outputs": [{"agent": "question", "status": "error", "output": "出题失败"}],
            }

        qset_id = uuid.uuid4().hex[:16]
        qset = QuestionSet(
            question_set_id=qset_id,
            course_id=course_id,
            chapter=chapter,
            knowledge_point_ids=kp_ids,
            questions=questions,
        )
        qset.compute_total_score()
        if kp_ids:
            qset.compute_coverage(kp_ids)

        type_counts: dict[str, int] = {}
        for q in questions:
            type_counts[q.type.value] = type_counts.get(q.type.value, 0) + 1
        type_summary = "、".join(f"{t} {c}题" for t, c in type_counts.items())
        summary = f"已生成 {len(questions)} 道题目（{type_summary}），总分 {qset.total_score} 分"

        return {
            "question_set": qset.model_dump(),
            "agent_outputs": [{
                "agent": "question",
                "status": "success",
                "question_set_id": qset_id,
                "question_count": len(questions),
                "total_score": qset.total_score,
                "output": summary,
            }],
        }

    async def validate_node(state: QuestionState) -> dict:
        """Validate and reflect on generated questions, then send notification."""
        qset_dict = state.get("question_set")
        if not qset_dict:
            return {"agent_outputs": []}
        questions = [Question(**q) for q in qset_dict.get("questions", [])]
        warnings = validate_questions(questions)
        if warnings:
            logger.warning("Question validation warnings: %s", warnings)

        # Run reflection review (4.D)
        try:
            questions = await reflect_questions(questions)
            flagged = [q for q in questions if q.needs_regeneration]
            if flagged:
                logger.info("Reflection flagged %d questions", len(flagged))
        except Exception:
            logger.debug("Question reflection failed, continuing")

        # Send notification
        teacher_id = state.get("teacher_id", "")
        if teacher_id and qset_dict:
            try:
                from src.services.notification_service import create_notification

                count = len(questions)
                await create_notification(
                    teacher_id=teacher_id,
                    type_="agent",
                    title="试题生成完成",
                    message=f"已生成 {count} 道题目，可前往试卷管理查看。",
                    related_id=qset_dict.get("question_set_id"),
                    related_type="exam",
                )
            except Exception:
                logger.debug("Failed to send question notification")

        return {"agent_outputs": []}

    graph = StateGraph(QuestionState)
    graph.add_node("load_knowledge", load_knowledge_node)
    graph.add_node("generate_questions", generate_questions_node)
    graph.add_node("validate", validate_node)
    graph.set_entry_point("load_knowledge")
    graph.add_edge("load_knowledge", "generate_questions")
    graph.add_edge("generate_questions", "validate")
    graph.add_edge("validate", END)
    return graph


# ══════════════════════════════════════════════════════════════════
# NEW PIPELINE: Four-stage question generation with RAG grounding
# ══════════════════════════════════════════════════════════════════

# ── Token optimisation constants ─────────────────────────────────

MAX_CHUNK_TEXT_LENGTH = 600       # Per-chunk text truncation limit (~300 tokens)
MAX_CHUNKS_PER_QUESTION = 3      # Max chunks per question
MAX_SOURCE_CONTEXT_LENGTH = 1800  # Total source context char limit per question
MAX_BATCH_SIZE = 5                # Max questions per batch (same KP + type)
LLM_CALL_TIMEOUT = 90            # asyncio.wait_for timeout per LLM call (seconds)
_QUESTION_LLM_TIMEOUT = 90       # httpx request_timeout for question generation (seconds)
_QUESTION_LLM_MAX_RETRIES = 1    # Max retries for question LLM (fewer retries, longer per-call)
LLM_CONCURRENCY = 3              # Max concurrent LLM calls

# ── Score map by question type ───────────────────────────────────

_DEFAULT_SCORE_MAP: dict[str, int] = {
    "choice": 3,
    "fill": 3,
    "true_false": 2,
    "short_answer": 10,
    "essay": 20,
}

# ── New pipeline prompts ─────────────────────────────────────────

OUTLINE_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位高校出题规划专家。请根据以下知识点列表和模板参数，为每道题规划出题方向。

## 知识点列表：
{knowledge_points}

## 模板参数：
- 题型分配：{type_allocation}
- 难度分布：{difficulty_dist}
- 认知层次分布：{cognitive_dist}
{weak_points_hint}

## 输出要求：
为每道题输出一个 JSON 对象，包含：
- index: 题目序号（从 1 开始）
- question_type: 题型
- knowledge_point_id: 知识点 ID
- knowledge_point_name: 知识点名称
- difficulty: easy/medium/hard
- cognitive_level: remember/understand/apply/analyze/evaluate/create
- description_hint: 出题方向提示（15-30字，描述考查角度和情境，每题不同）
- score: 分值

## 绝对要求：
- 直接输出 JSON 数组，不要输出任何解释或 markdown 标记
- 同知识点的不同题目必须考查不同侧面
- 严格按题型数量分配
"""),
    ("human", "讲次：{lecture_title}\n\n请生成 {total_count} 道题的出题大纲，直接输出 JSON 数组。"),
])


BATCH_QUESTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位高校试题命制专家。请根据知识背景和出题要求，生成高质量的考试题目。

## 知识背景（仅供出题参考，学生不可见）：
{source_context}

## 出题要求：
{batch_requirements}

## 每道题必须包含以下字段，严格按 JSON 数组输出：
[
  {{
    "question_id": "Q001",
    "type": "{question_type}",
    "difficulty": "easy|medium|hard",
    "bloom_level": "remember|understand|apply|analyze|evaluate|create",
    "stem": "题干",
    "options": ["A. xxx", "B. xxx", "C. xxx", "D. xxx"],
    "answer": "标准答案",
    "explanation": "答案解析",
    "score": 10
  }}
]

## 题型注意事项：
1. 选择题(choice)：选项不少于4个，答案为选项字母（A/B/C/D）
2. 填空题(fill)：题干中用____标记空位，答案为填入内容
3. 判断题(true_false)：options 固定为 ["正确", "错误"]，答案为 "正确" 或 "错误"
4. 简答题(short_answer)：答案包含 3-5 个评分要点
5. 论述题(essay)：答案详细，包含评分维度和参考要点
6. 非选择题和非判断题的 options 留空数组

## 主观题额外要求（简答题/论述题）：
为每道主观题额外输出 "rubric" 字段：
{{
  "total_score": 分值,
  "scoring_dimensions": [
    {{"dimension_name": "维度名", "max_score": 分值, "scoring_criteria": [
      {{"level": "优秀", "score_range": "8-10", "description": "标准"}},
      {{"level": "良好", "score_range": "5-7", "description": "标准"}},
      {{"level": "及格", "score_range": "3-4", "description": "标准"}},
      {{"level": "不及格", "score_range": "0-2", "description": "标准"}}
    ]}}
  ],
  "sample_answer": "参考答案要点",
  "grading_notes": "阅卷注意事项"
}}

## 绝对要求：
- 直接输出 JSON 数组，不要输出任何解释或 markdown 标记
- 题目内容必须基于知识背景，不可凭空编造
- 每题考查不同侧面，不可重复同一考点
- **禁止在题干中使用"根据材料""根据上述材料""根据以上内容"等表述**。知识背景仅用于确保题目内容的准确性，不是学生能看到的阅读材料。题干必须是自包含的、学生无需额外材料即可作答的独立题目
- 如果某个知识点确实需要引用一段文本作为阅读材料（如案例分析题），则必须将该文本完整嵌入 stem 字段中，格式为："阅读以下材料：\\n[材料正文]\\n\\n请回答：[问题]"
"""),
    ("human", "请生成 {count} 道{type_name}，直接输出 JSON 数组。"),
])


# ── Chunk truncation ─────────────────────────────────────────────


def _truncate_chunks(
    chunks: list[dict[str, Any]],
    max_chunks: int = MAX_CHUNKS_PER_QUESTION,
) -> list[dict[str, Any]]:
    """Truncate chunks: each ≤600 chars (prefer sentence boundary), total ≤1800 chars."""
    truncated: list[dict[str, Any]] = []
    total_length = 0

    for chunk in chunks[:max_chunks]:
        text = chunk.get("text", "")
        if len(text) > MAX_CHUNK_TEXT_LENGTH:
            cut_pos = text[:MAX_CHUNK_TEXT_LENGTH].rfind("。")
            if cut_pos == -1:
                cut_pos = MAX_CHUNK_TEXT_LENGTH
            else:
                cut_pos += 1  # include the period
            text = text[:cut_pos]

        if total_length + len(text) > MAX_SOURCE_CONTEXT_LENGTH:
            remaining = MAX_SOURCE_CONTEXT_LENGTH - total_length
            if remaining > 100:
                text = text[:remaining]
            else:
                break

        truncated.append({**chunk, "text": text})
        total_length += len(text)

    return truncated


# ── Pre-fetch chunks by knowledge point ──────────────────────────


async def _prefetch_chunks_by_knowledge_point(
    outline: list[QuestionOutlineItem],
    course_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """Pre-fetch and cache chunks grouped by knowledge point.

    Each unique KP is retrieved once, then truncated.
    """
    from src.agents.tools.question_tools import retrieve_knowledge_chunks

    kp_ids_seen: set[str] = set()
    unique_kps: list[tuple[str, str, str]] = []  # (id, name, hint)
    for item in outline:
        if item.knowledge_point_id and item.knowledge_point_id not in kp_ids_seen:
            kp_ids_seen.add(item.knowledge_point_id)
            unique_kps.append((
                item.knowledge_point_id,
                item.knowledge_point_name,
                item.description_hint,
            ))

    kp_chunks: dict[str, list[dict[str, Any]]] = {}
    sem = asyncio.Semaphore(5)

    async def _fetch_one(kp_id: str, kp_name: str, hint: str) -> None:
        async with sem:
            try:
                raw = await retrieve_knowledge_chunks(kp_name, hint, course_id, n_results=5)
                kp_chunks[kp_id] = _truncate_chunks(raw)
            except Exception:
                logger.warning("Failed to fetch chunks for KP %s", kp_id)
                kp_chunks[kp_id] = []

    await asyncio.gather(*[_fetch_one(kp_id, name, hint) for kp_id, name, hint in unique_kps])
    return kp_chunks


# ── Batch grouping ───────────────────────────────────────────────


def _group_outline_for_batch(
    outline: list[QuestionOutlineItem],
) -> list[list[QuestionOutlineItem]]:
    """Group outline items by (knowledge_point_id, question_type), each ≤MAX_BATCH_SIZE."""
    groups: dict[tuple[str, str], list[QuestionOutlineItem]] = {}
    for item in outline:
        key = (item.knowledge_point_id, item.question_type)
        groups.setdefault(key, []).append(item)

    batches: list[list[QuestionOutlineItem]] = []
    for items in groups.values():
        for i in range(0, len(items), MAX_BATCH_SIZE):
            batches.append(items[i : i + MAX_BATCH_SIZE])

    return batches


# ── Stage 1: Outline generation ──────────────────────────────────


async def generate_outline(
    knowledge_points: list[dict[str, str]],
    template: ExamPreset,
    weak_points: list[str] | None = None,
    lecture_title: str = "",
) -> list[QuestionOutlineItem]:
    """Stage 1: Generate question outline from knowledge points and template.

    Args:
        knowledge_points: List of {"id": "KP001", "name": "xxx"}.
        template: ExamPreset with question_types, difficulty, cognitive.
        weak_points: Optional list of weak knowledge point IDs.
        lecture_title: Optional lecture title for context.

    Returns:
        List of QuestionOutlineItem.
    """
    if not knowledge_points:
        knowledge_points = [{"id": "GENERAL", "name": "综合知识"}]

    # Adaptive difficulty (4.E)
    if weak_points is not None:
        weak_ratio = len(weak_points) / max(len(knowledge_points), 1)
        template.difficulty = _adjust_difficulty_from_analytics(template.difficulty, weak_ratio)

    # Calculate total count and type allocation
    total_count = sum(template.question_types.values())
    if total_count == 0:
        total_count = 10
        template.question_types = {"choice": 5, "fill": 3, "true_false": 2}

    type_allocation_parts: list[str] = []
    type_name_map = {
        "choice": "选择题", "fill": "填空题", "true_false": "判断题",
        "short_answer": "简答题", "essay": "论述题",
    }
    for qtype, count in template.question_types.items():
        if count > 0:
            score = _DEFAULT_SCORE_MAP.get(qtype, 5)
            type_allocation_parts.append(f"{type_name_map.get(qtype, qtype)} {count} 道（每道 {score} 分）")

    kp_text = json.dumps(knowledge_points, ensure_ascii=False)
    type_text = "；".join(type_allocation_parts)
    diff_text = f"易 {template.difficulty.easy:.0%}，中 {template.difficulty.medium:.0%}，难 {template.difficulty.hard:.0%}"
    cog_text = (
        f"记忆 {template.cognitive.remember:.0%}，理解 {template.cognitive.understand:.0%}，"
        f"应用 {template.cognitive.apply:.0%}，分析 {template.cognitive.analyze:.0%}，"
        f"评价 {template.cognitive.evaluate:.0%}，创造 {template.cognitive.create:.0%}"
    )
    weak_hint = ""
    if weak_points:
        weak_hint = f"\n- 薄弱知识点（请增加出题比例）：{', '.join(weak_points)}"

    llm = get_llm(temperature=0.3, timeout=_QUESTION_LLM_TIMEOUT, max_retries=_QUESTION_LLM_MAX_RETRIES)
    prompt = OUTLINE_PROMPT.format_messages(
        knowledge_points=kp_text,
        type_allocation=type_text,
        difficulty_dist=diff_text,
        cognitive_dist=cog_text,
        weak_points_hint=weak_hint,
        lecture_title=lecture_title or "综合测试",
        total_count=total_count,
    )

    try:
        response = await asyncio.wait_for(llm.ainvoke(prompt), timeout=LLM_CALL_TIMEOUT)
    except Exception as exc:
        logger.error("Outline generation LLM call failed: %s", exc)
        # Fallback: generate outline programmatically
        return _generate_outline_fallback(knowledge_points, template)

    raw = _parse_questions_json(response.content)
    if raw is None:
        logger.warning("Outline LLM output parse failed, using fallback")
        return _generate_outline_fallback(knowledge_points, template)

    items: list[QuestionOutlineItem] = []
    for i, item_data in enumerate(raw):
        try:
            items.append(QuestionOutlineItem(
                index=item_data.get("index", i + 1),
                question_type=item_data.get("question_type", "choice"),
                knowledge_point_id=item_data.get("knowledge_point_id", ""),
                knowledge_point_name=item_data.get("knowledge_point_name", ""),
                difficulty=item_data.get("difficulty", "medium"),
                cognitive_level=item_data.get("cognitive_level", "understand"),
                description_hint=item_data.get("description_hint", ""),
                score=item_data.get("score", _DEFAULT_SCORE_MAP.get(item_data.get("question_type", "choice"), 5)),
            ))
        except Exception:
            logger.warning("Skipping invalid outline item at index %d", i)

    if not items:
        return _generate_outline_fallback(knowledge_points, template)

    return items


def _generate_outline_fallback(
    knowledge_points: list[dict[str, str]],
    template: ExamPreset,
) -> list[QuestionOutlineItem]:
    """Programmatic fallback for outline generation."""
    items: list[QuestionOutlineItem] = []
    idx = 1
    kp_count = len(knowledge_points)

    difficulties = ["easy", "medium", "hard"]
    diff_weights = [template.difficulty.easy, template.difficulty.medium, template.difficulty.hard]
    cognitives = ["remember", "understand", "apply", "analyze", "evaluate", "create"]
    cog_weights = [
        template.cognitive.remember, template.cognitive.understand,
        template.cognitive.apply, template.cognitive.analyze,
        template.cognitive.evaluate, template.cognitive.create,
    ]

    for qtype, count in template.question_types.items():
        for i in range(count):
            kp = knowledge_points[i % kp_count]
            # Distribute difficulty based on weights
            diff_idx = _weighted_pick(diff_weights, i, count)
            cog_idx = _weighted_pick(cog_weights, i, count)

            items.append(QuestionOutlineItem(
                index=idx,
                question_type=qtype,
                knowledge_point_id=kp.get("id", ""),
                knowledge_point_name=kp.get("name", ""),
                difficulty=difficulties[diff_idx],
                cognitive_level=cognitives[cog_idx],
                description_hint="",
                score=_DEFAULT_SCORE_MAP.get(qtype, 5),
            ))
            idx += 1

    return items


def _weighted_pick(weights: list[float], current: int, total: int) -> int:
    """Pick an index based on cumulative weight distribution."""
    if total <= 0:
        return 0
    position = current / total
    cumulative = 0.0
    for i, w in enumerate(weights):
        cumulative += w
        if position < cumulative:
            return i
    return len(weights) - 1


# ── Cost estimation ──────────────────────────────────────────────


def estimate_generation_cost(
    outline: list[QuestionOutlineItem],
) -> dict[str, Any]:
    """Estimate token cost and time for generating questions from an outline.

    Args:
        outline: The question outline.

    Returns:
        Dict with estimated_total_tokens, estimated_time_seconds, estimated_time_display,
        batch_count, total_questions.
    """
    batches = _group_outline_for_batch(outline)
    batch_count = len(batches)

    # Estimate tokens per batch:
    # ~500 system prompt + ~600 source context + ~200 per question output
    total_tokens = 0
    for batch in batches:
        prompt_tokens = 500 + 900  # system + source context (~1800 chars / 2)
        output_tokens = 200 * len(batch)
        total_tokens += prompt_tokens + output_tokens

    # Estimate time: ~3 concurrent, each batch ~4s
    import math
    time_seconds = math.ceil(batch_count / LLM_CONCURRENCY) * 4

    if time_seconds < 60:
        time_display = f"约 {time_seconds} 秒"
    else:
        time_display = f"约 {time_seconds // 60} 分 {time_seconds % 60} 秒"

    return {
        "estimated_total_tokens": total_tokens,
        "estimated_time_seconds": time_seconds,
        "estimated_time_display": time_display,
        "batch_count": batch_count,
        "total_questions": len(outline),
    }


# ── Build questions from parsed JSON ────────────────────────────

# Normalize LLM output type/difficulty to valid enum values
_TYPE_NORMALIZE: dict[str, str] = {
    "choice": "choice", "选择题": "choice", "单选题": "choice", "多选题": "choice",
    "fill": "fill", "填空题": "fill", "fill_blank": "fill",
    "true_false": "true_false", "true/false": "true_false",
    "truefalse": "true_false", "判断题": "true_false",
    "short_answer": "short_answer", "简答题": "short_answer",
    "essay": "essay", "论述题": "essay",
}

_DIFFICULTY_NORMALIZE: dict[str, str] = {
    "easy": "easy", "简单": "easy",
    "medium": "medium", "中等": "medium",
    "hard": "hard", "困难": "hard",
}


def _normalize_type(raw: str, fallback: str) -> str:
    """Normalize a question type string to a valid QuestionType enum value."""
    return _TYPE_NORMALIZE.get(raw.strip().lower(), fallback) if raw else fallback


def _normalize_difficulty(raw: str, fallback: str) -> str:
    """Normalize a difficulty string to a valid Difficulty enum value."""
    return _DIFFICULTY_NORMALIZE.get(raw.strip().lower(), fallback) if raw else fallback


def _build_questions_from_parsed(
    data: list[dict[str, Any]],
    batch: list[QuestionOutlineItem],
    source_ids: list[str],
    source_texts: list[str],
) -> list[Question]:
    """Convert parsed JSON dicts + outline metadata into Question objects."""
    questions: list[Question] = []
    for i, qd in enumerate(data):
        outline_item = batch[i] if i < len(batch) else batch[-1]
        try:
            rubric = None
            if qd.get("rubric"):
                try:
                    rubric = SubjectiveRubric(**qd["rubric"])
                except Exception:
                    pass

            q = Question(
                question_id=qd.get("question_id", f"Q{uuid.uuid4().hex[:8]}"),
                type=_normalize_type(qd.get("type", ""), outline_item.question_type),
                difficulty=_normalize_difficulty(qd.get("difficulty", ""), outline_item.difficulty),
                bloom_level=qd.get("bloom_level", outline_item.cognitive_level),
                knowledge_point_ids=[outline_item.knowledge_point_id] if outline_item.knowledge_point_id else [],
                knowledge_point_id=outline_item.knowledge_point_id,
                knowledge_point_name=outline_item.knowledge_point_name,
                stem=qd.get("stem", ""),
                options=qd.get("options", []),
                answer=qd.get("answer", ""),
                explanation=qd.get("explanation", ""),
                score=qd.get("score", outline_item.score or _DEFAULT_SCORE_MAP.get(outline_item.question_type, 5)),
                source_chunk_ids=source_ids,
                source_chunks_text=source_texts,
                rubric=rubric,
                origin="ai_generated",
            )
            questions.append(q)
        except Exception as exc:
            logger.warning(
                "Failed to build question from parsed data at index %d: %s | raw=%s",
                i, exc, qd,
            )

    return questions


# ── Stage 2: Batch generation ────────────────────────────────────

_TYPE_NAME_MAP = {
    "choice": "选择题", "fill": "填空题", "true_false": "判断题",
    "short_answer": "简答题", "essay": "论述题",
}


async def _generate_batch(
    batch: list[QuestionOutlineItem],
    kp_chunks: dict[str, list[dict[str, Any]]],
    semaphore: asyncio.Semaphore,
) -> list[Question]:
    """Generate a batch of questions (same KP + type) with a single LLM call.

    Args:
        batch: Outline items for this batch (1-5 items).
        kp_chunks: Pre-fetched chunks mapping.
        semaphore: Concurrency limiter.

    Returns:
        List of generated Question objects. Empty list on failure.
    """
    async with semaphore:
        representative = batch[0]
        chunks = kp_chunks.get(representative.knowledge_point_id, [])

        source_ids = [c["chunk_id"] for c in chunks if c.get("chunk_id")]
        source_texts = [c["text"] for c in chunks if c.get("text")]
        source_context = "\n---\n".join(source_texts) if source_texts else "暂无参考材料"

        # Build batch requirements
        requirements_parts: list[str] = []
        for item in batch:
            requirements_parts.append(
                f"第{item.index}题：{_TYPE_NAME_MAP.get(item.question_type, item.question_type)}，"
                f"难度={item.difficulty}，认知层次={item.cognitive_level}，"
                f"分值={item.score}分"
                + (f"，方向提示：{item.description_hint}" if item.description_hint else "")
            )
        batch_req = "\n".join(requirements_parts)

        if len(batch) > 1:
            batch_req += "\n\n注意：每题必须考查不同侧面，不可重复同一考点。"

        type_name = _TYPE_NAME_MAP.get(representative.question_type, representative.question_type)

        llm = get_llm(temperature=0.5, timeout=_QUESTION_LLM_TIMEOUT, max_retries=_QUESTION_LLM_MAX_RETRIES)
        prompt = BATCH_QUESTION_PROMPT.format_messages(
            source_context=source_context,
            batch_requirements=batch_req,
            question_type=representative.question_type,
            count=len(batch),
            type_name=type_name,
        )

        try:
            response = await asyncio.wait_for(llm.ainvoke(prompt), timeout=LLM_CALL_TIMEOUT)
        except Exception as exc:
            logger.error("Batch generation failed for KP=%s type=%s: %s",
                         representative.knowledge_point_id, representative.question_type, exc)
            return []

        raw = _parse_questions_json(response.content)
        if raw is None:
            logger.warning("Batch JSON parse failed for KP=%s type=%s",
                           representative.knowledge_point_id, representative.question_type)
            return []

        return _build_questions_from_parsed(raw, batch, source_ids, source_texts)


async def _run_batch_with_index(
    idx: int,
    batch: list[QuestionOutlineItem],
    kp_chunks: dict[str, list[dict[str, Any]]],
    sem: asyncio.Semaphore,
) -> tuple[int, list[Question]]:
    """Wrapper to track batch index through as_completed."""
    result = await _generate_batch(batch, kp_chunks, sem)
    return idx, result


async def generate_questions_pipeline(
    outline: list[QuestionOutlineItem],
    course_id: str = "",
    on_batch_ready: Callable[[list[Question], int, int], Awaitable[None]] | None = None,
) -> tuple[list[Question], list[QuestionOutlineItem]]:
    """Stage 2: Batch concurrent generation with real-time push.

    Args:
        outline: Question outline items.
        course_id: Course ID.
        on_batch_ready: Async callback (batch_questions, completed_count, total_count).

    Returns:
        Tuple of (successful questions, failed outline items).
    """
    # 1. Pre-fetch chunks (one retrieval per unique KP)
    kp_chunks = await _prefetch_chunks_by_knowledge_point(outline, course_id)

    # 2. Group outline for batching
    batches = _group_outline_for_batch(outline)
    total_batches = len(batches)

    # 3. Concurrent generation with semaphore
    sem = asyncio.Semaphore(LLM_CONCURRENCY)
    all_questions: list[Question] = []
    failed_items: list[QuestionOutlineItem] = []
    completed = 0

    tasks = [
        asyncio.create_task(_run_batch_with_index(i, batch, kp_chunks, sem))
        for i, batch in enumerate(batches)
    ]

    for coro in asyncio.as_completed(tasks):
        try:
            idx, batch_questions = await coro
        except Exception as exc:
            logger.error("Batch task raised: %s", exc)
            continue

        completed += 1

        if batch_questions:
            all_questions.extend(batch_questions)
            if on_batch_ready:
                try:
                    await on_batch_ready(batch_questions, completed, total_batches)
                except Exception:
                    logger.debug("on_batch_ready callback failed")
        else:
            # Track failed items for retry
            if idx < len(batches):
                failed_items.extend(batches[idx])

    # 4. Retry failed batches one-by-one
    if failed_items:
        logger.info("Retrying %d failed outline items individually", len(failed_items))
        retry_sem = asyncio.Semaphore(LLM_CONCURRENCY)
        for item in failed_items[:]:
            single_batch = [item]
            result = await _generate_batch(single_batch, kp_chunks, retry_sem)
            if result:
                all_questions.extend(result)
                failed_items.remove(item)

    return all_questions, failed_items


# ── Stage 3: Validation ──────────────────────────────────────────


def _validate_choice(q: Question) -> list[str]:
    """Validate a choice question."""
    issues: list[str] = []
    if len(q.options) < 4:
        issues.append("选择题选项不足4个")
    if not q.answer.strip():
        issues.append("答案为空")
    elif q.answer.strip().upper() not in {"A", "B", "C", "D", "E", "F"}:
        # Check if answer is full text (not letter)
        if not any(q.answer.strip() in opt for opt in q.options):
            issues.append(f"答案 '{q.answer}' 不在选项范围内")
    return issues


def _validate_fill(q: Question) -> list[str]:
    """Validate a fill-in-the-blank question."""
    issues: list[str] = []
    if "____" not in q.stem and "___" not in q.stem and "__" not in q.stem:
        issues.append("填空题题干缺少空位标记(____)")
    if not q.answer.strip():
        issues.append("答案为空")
    return issues


def _validate_true_false(q: Question) -> list[str]:
    """Validate a true/false question."""
    issues: list[str] = []
    if q.answer.strip() not in {"正确", "错误", "对", "错", "True", "False", "true", "false"}:
        issues.append(f"判断题答案应为'正确'或'错误'，当前为'{q.answer}'")
    return issues


def _validate_subjective(q: Question) -> list[str]:
    """Validate a subjective question (short_answer / essay)."""
    issues: list[str] = []
    if not q.answer.strip():
        issues.append("答案为空")
    if len(q.answer.strip()) < 10:
        issues.append("主观题答案过短，应包含详细评分要点")
    return issues


_VALIDATOR_MAP: dict[str, Callable[[Question], list[str]]] = {
    "choice": _validate_choice,
    "fill": _validate_fill,
    "true_false": _validate_true_false,
    "short_answer": _validate_subjective,
    "essay": _validate_subjective,
}


async def _batch_dedup(
    questions: list[Question],
    threshold: float = 0.85,
) -> None:
    """In-batch semantic dedup using embedding + numpy cosine similarity matrix.

    Marks duplicate questions in their validation_result.
    """
    if len(questions) < 2:
        return

    try:
        import numpy as np
        from src.db.chroma import get_embedding_fn

        contents = [q.stem for q in questions]
        loop = asyncio.get_running_loop()
        embedding_fn = get_embedding_fn()
        vectors = await loop.run_in_executor(None, embedding_fn, contents)

        if not vectors or len(vectors) != len(questions):
            return

        arr = np.array(vectors)
        # Normalize
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        arr = arr / norms
        # Cosine similarity matrix
        sim_matrix = arr @ arr.T

        seen: set[int] = set()
        for i in range(len(questions)):
            if i in seen:
                continue
            for j in range(i + 1, len(questions)):
                if j in seen:
                    continue
                if sim_matrix[i][j] >= threshold:
                    seen.add(j)
                    if questions[j].validation_result is None:
                        questions[j].validation_result = QuestionValidation()
                    questions[j].validation_result.is_valid = False
                    questions[j].validation_result.issues.append(
                        f"与题目 {questions[i].question_id} 语义重复（相似度 {sim_matrix[i][j]:.2f}）"
                    )
                    questions[j].validation_result.similarity_score = float(sim_matrix[i][j])
                    questions[j].validation_result.similar_question_id = questions[i].question_id

    except ImportError:
        logger.warning("numpy not available, skipping batch dedup")
    except Exception:
        logger.warning("Batch dedup failed", exc_info=True)


async def validate_questions_pipeline(
    questions: list[Question],
    course_id: str = "",
) -> list[Question]:
    """Stage 3: Rule validation + semantic dedup + grounding score.

    Args:
        questions: Generated questions to validate.
        course_id: Course ID for bank dedup.

    Returns:
        Questions with validation_result populated.
    """
    from src.agents.tools.question_tools import check_question_similarity, compute_grounding_score

    # 1. Rule validation
    for q in questions:
        q_type = q.type.value if hasattr(q.type, "value") else str(q.type)
        validator = _VALIDATOR_MAP.get(q_type)
        issues: list[str] = []

        if not q.stem.strip():
            issues.append("题干为空")
        if validator:
            issues.extend(validator(q))

        if q.validation_result is None:
            q.validation_result = QuestionValidation()
        q.validation_result.issues.extend(issues)
        if issues:
            q.validation_result.is_valid = False

    # 2. Batch dedup
    await _batch_dedup(questions)

    # 3. Bank dedup + grounding score (concurrent)
    async def _check_one(q: Question) -> None:
        if q.validation_result and not q.validation_result.is_valid:
            # Already marked invalid by dedup, skip bank check
            if q.validation_result.similarity_score > 0:
                return

        try:
            sim_result = await check_question_similarity(q.stem, course_id)
            if q.validation_result is None:
                q.validation_result = QuestionValidation()
            if sim_result["is_duplicate"]:
                q.validation_result.issues.append(
                    f"与题库中题目相似（相似度 {sim_result['similarity_score']:.2f}）"
                )
                q.validation_result.similarity_score = sim_result["similarity_score"]
                q.validation_result.similar_question_id = sim_result["similar_question_id"]
        except Exception:
            pass

        # Grounding score
        try:
            score = await compute_grounding_score(q.stem, q.source_chunk_ids, course_id)
            if q.validation_result is None:
                q.validation_result = QuestionValidation()
            q.validation_result.grounding_score = score
            if not q.source_chunk_ids:
                q.validation_result.issues.append("no_source_grounding")
        except Exception:
            pass

    await asyncio.gather(*[_check_one(q) for q in questions])

    return questions
