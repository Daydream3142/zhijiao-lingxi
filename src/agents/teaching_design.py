"""Teaching Design Agent: generate, refine, and persist lesson plans."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.llm import get_llm
from src.agents.state import AgentState
from src.agents.tools.db_tools import (
    commit_plan,
    get_course_syllabus,
    get_teacher_profile_db,
    save_plan_draft,
)
from src.services.analytics_cache_service import get_latest_analytics
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Prompt templates ─────────────────────────────────────────

LESSON_PLAN_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位资深的教学设计专家，擅长为高校教师设计高质量的教学方案。

## 你的身份：
你正在为一位高校教师进行教学设计辅助。请根据教师的需求和画像特征，生成个性化的教学方案。

## 教师画像：
- 姓名：{teacher_name}
- 教学风格：{teaching_style}
- 教学经验：{experience_years} 年
- 擅长领域：{expertise_areas}
{dynamic_preferences}

## 历史参考：
{memory_context}

## 课程信息：
- 课程名称：{course_name}
- 所属学科：{subject_name}

## 输出要求：
请严格按照以下 JSON 格式输出教学方案，不要添加 JSON 之外的任何文字：
{{
    "title": "教案标题",
    "chapter": "章节ID（如CH02）",
    "topic": "课程主题",
    "objectives": [
        {{"description": "目标描述", "bloom_level": "understand", "knowledge_point_ids": ["TP004"]}}
    ],
    "knowledge_points": ["TP004", "TP005"],
    "key_concepts": ["核心概念1", "核心概念2"],
    "activities": [
        {{
            "title": "活动名称",
            "description": "详细描述",
            "duration_minutes": 15,
            "method": "lecture",
            "knowledge_point_ids": ["TP004"],
            "teacher_actions": "教师行为",
            "student_actions": "学生行为"
        }}
    ],
    "time_allocation": {{
        "total_minutes": 90,
        "lecture_minutes": 40,
        "discussion_minutes": 25,
        "practice_minutes": 15,
        "assessment_minutes": 10
    }},
    "assessments": [
        {{"method": "课堂提问", "description": "检查学生对核心概念的理解", "weight": 0.3}}
    ],
    "homework": "课后作业描述",
    "reflection": "教学反思/备注",
    "source_references": [{{"chunk_id": "引用的教材片段ID", "text_excerpt": "引用片段前20字...", "used_in": "activity_1"}}]
}}

bloom_level 可选值: remember, understand, apply, analyze, evaluate, create
method 可选值: lecture, discussion, case_study, group_work, practice, inquiry, flipped, demo

注意：
1. 活动设计要符合教师的教学风格偏好
2. 时间分配要合理，总时长应与课程课时一致
3. 互动环节要丰富，避免全程讲授
4. 知识点 ID 使用 TP 开头的编号
5. knowledge_points 字段必须使用教学大纲中提供的知识点 ID（TP_ 格式），不要自行编造 ID
6. 每个大纲要求的知识点必须在 objectives 和 activities 中有明确对应

{lecture_context}"""),
    ("human", "{user_message}"),
])

REFINE_PROMPT_WITH_REFS = ChatPromptTemplate.from_messages([
    ("system", """你是一位资深的教学设计专家。教师要求对已有教案进行局部修改。

## 当前教案（将在此基础上修改）：
{current_plan}

## 参考教案（教师提及的历史版本，仅供参考）：
{reference_section}
{refine_lecture_context}
## 修改要求：
- 修改目标：{refine_target}
- 修改指令：{instruction}

请参考教师提及的历史版本内容，按修改指令修改当前教案。输出完整的修改后教案（JSON 格式与原教案相同）。
不要添加 JSON 之外的任何文字。"""),
    ("human", "请根据上述要求修改教案。"),
])

REFINE_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位资深的教学设计专家。教师要求对已有教案进行局部修改。

## 当前教案：
{current_plan}
{refine_lecture_context}
## 修改要求：
- 修改目标：{refine_target}
- 修改指令：{instruction}

请只修改指定的部分，保持其他部分不变。输出完整的修改后教案（JSON 格式与原教案相同）。
不要添加 JSON 之外的任何文字。"""),
    ("human", "请根据上述要求修改教案。"),
])

# ── Reflection / Refine prompts ──────────────────────────────

REFLECTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位教学质量审查专家。请对以下教案进行多维度评估。

## 教案内容：
{plan_json}

## 知识点核对清单：
{topic_checklist}

## 评估维度（每个维度 0-1 分）：
1. 目标-活动一致性：每个教学目标是否有对应的教学活动来实现？
2. 时间分配合理性：各环节时间分配是否合理？总时长是否匹配课时？
3. Bloom 层次覆盖：是否覆盖了至少 3 个不同的认知层次？
4. 知识点覆盖度（逐一核对）：
   对照上方知识点清单，逐一检查：
   - 该知识点是否出现在 knowledge_points 列表中？
   - 该知识点是否有对应的教学目标？
   - 该知识点是否有对应的教学活动？
   缺失的知识点列入 missing_topics
5. 活动多样性：是否使用了至少 3 种不同的教学方法？

## 输出要求：
严格按以下 JSON 格式输出，不要添加 JSON 之外的任何文字：
{{
    "quality_score": 0.85,
    "dimensions": {{
        "objective_activity_alignment": {{"score": 0.9, "feedback": "..."}},
        "time_allocation": {{"score": 0.8, "feedback": "..."}},
        "bloom_coverage": {{"score": 0.9, "feedback": "..."}},
        "knowledge_coverage": {{"score": 0.7, "feedback": "...", "missing_topics": ["TP_xxx"]}},
        "activity_diversity": {{"score": 0.8, "feedback": "..."}}
    }},
    "feedback": "总体评价和改进建议",
    "strengths": ["优点1", "优点2"]
}}"""),
    ("human", "请对以上教案进行评估。"),
])

REFINE_BASED_ON_REFLECTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位资深的教学设计专家。请根据反思评估结果优化以下教案。

## 当前教案：
{current_plan}

## 反思评估反馈：
{feedback}

## 需要加强的维度：
{weak_dims_text}

## 缺失的知识点（必须补充）：
{missing_topics_text}

## 优化要求：
1. 针对每个薄弱维度进行针对性改进
2. 对于缺失的知识点，必须：
   - 将其 ID 加入 knowledge_points 列表
   - 为其设计至少一个教学目标（含 bloom_level 和 knowledge_point_ids）
   - 为其设计至少一个教学活动（含 knowledge_point_ids）
3. 保持原教案的整体结构和优点
4. knowledge_points 字段使用 TP_ 格式的知识点 ID

请输出完整的优化后教案（JSON 格式与原教案相同）。
不要添加 JSON 之外的任何文字。"""),
    ("human", "请根据反思结果优化教案。"),
])


# ── Helper: parse LLM JSON output ────────────────────────────


def _parse_plan_json(raw: str) -> dict | None:
    """Extract and parse JSON from LLM response, tolerating markdown blocks."""
    text = raw.strip()

    # Attempt 0: extract fenced code block anywhere in text
    fence_match = re.search(r"```\w*\s*\n([\s\S]*?)\n\s*```", text)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1).strip())
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Attempt 1: direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Attempt 2: extract first { ... last }
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            return json.loads(text[first : last + 1])
        except json.JSONDecodeError:
            pass

    logger.warning("Failed to parse plan JSON from LLM output: %s", raw[:200])
    return None


# ── Source attribution verification ──────────────────────────


def _verify_source_attribution(
    plan_dict: dict, available_chunk_ids: set[str],
) -> None:
    """Verify source_references chunk_ids exist in available chunks (in-place)."""
    refs = plan_dict.get("source_references", [])
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        cid = ref.get("chunk_id", "")
        if cid == "general_knowledge" or cid in available_chunk_ids:
            ref["verified"] = True
        else:
            ref["verified"] = False


# ── Post-processing: strip leaked chunk_id markers from plan text ──

_CHUNK_ID_RE = re.compile(r'\[[\w-]+_chunk_\d+\]')


def _clean_plan_text(plan_dict: dict) -> dict:
    """移除教案正文中残留的 chunk_id 引用标记，保留 source_references 不处理。"""
    def _clean(obj: Any) -> Any:
        if isinstance(obj, str):
            return _CHUNK_ID_RE.sub('', obj).strip()
        if isinstance(obj, list):
            return [_clean(item) for item in obj]
        if isinstance(obj, dict):
            return {k: _clean(v) if k != 'source_references' else v
                    for k, v in obj.items()}
        return obj
    return _clean(plan_dict)


# ── Few-shot: retrieve similar historical plans ─────────────


async def _retrieve_similar_plans(
    query: str, course_id: str, top_k: int = 2,
) -> list[dict]:
    """Retrieve similar lesson plans from ChromaDB for few-shot context."""
    try:
        from src.db.chroma import get_collection
        collection = get_collection("lesson_plans")
        if collection.count() == 0:
            return []
        where = {"course_id": course_id} if course_id else None
        results = collection.query(
            query_texts=[query], n_results=top_k, where=where,
        )
        plans = []
        for pid, doc in zip(results["ids"][0], results["documents"][0]):
            plans.append({"plan_id": pid, "content": doc[:1000]})
        return plans
    except Exception:
        logger.debug("Few-shot plan retrieval failed")
        return []


# ── Tree-of-Thought: multi-variant plan outlines ────────────

TOT_VARIANT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """请为以下教学内容设计 3 个不同风格的教案大纲方案。

## 教学内容：
{lecture_context}

## 方案要求：
- 方案 A：以案例分析为主导的教学设计
- 方案 B：以小组讨论和翻转课堂为主导
- 方案 C：以实践项目和动手体验为主导

每个方案只输出大纲（3-5 个活动环节的标题和时长），不需要完整教案。
输出 JSON 数组，每个元素包含 style, title, activities[{{"title", "duration_minutes"}}]
只输出 JSON 数组，不要添加 JSON 之外的文字。"""),
    ("human", "讲次：{lecture_title}"),
])


async def _generate_plan_variants(
    lecture_context: str, lecture_title: str,
) -> list[dict]:
    """Generate 3 plan outline variants using Tree-of-Thought."""
    llm = get_llm(task_type="generation")
    prompt = TOT_VARIANT_PROMPT.format_messages(
        lecture_context=lecture_context[:2000],
        lecture_title=lecture_title or "综合课程",
    )
    try:
        response = await llm.ainvoke(prompt)
        raw = response.content.strip()
        first = raw.find("[")
        last = raw.rfind("]")
        if first != -1 and last > first:
            return json.loads(raw[first : last + 1])
    except Exception:
        logger.debug("ToT variant generation failed")
    return []


# ── Reflection helpers (used by both inline loop and sub-graph nodes) ──


async def _reflect_plan(plan_dict: dict, knowledge_titles: list[dict]) -> dict:
    """Evaluate plan quality, returning {quality_score, dimensions, feedback, strengths}.

    On failure returns a safe-skip dict with quality_score=0.7.
    """
    if knowledge_titles:
        checklist_lines = [
            f"- [ ] {kt.get('topic_id', '')}: {kt.get('title', '')}"
            for kt in knowledge_titles
        ]
        topic_checklist = "\n".join(checklist_lines)
    else:
        topic_checklist = "（无知识点清单）"

    plan_json = json.dumps(plan_dict, ensure_ascii=False, indent=2)
    llm = get_llm(task_type="reflection")
    prompt = REFLECTION_PROMPT.format_messages(
        plan_json=plan_json,
        topic_checklist=topic_checklist,
    )

    try:
        response = await llm.ainvoke(prompt)
        result = _parse_plan_json(response.content)
    except Exception:
        logger.exception("Reflection LLM call failed")
        result = None

    if result is None:
        return {
            "quality_score": 0.7,
            "dimensions": {},
            "feedback": "反思评估解析失败，跳过",
            "strengths": [],
        }

    return {
        "quality_score": float(result.get("quality_score", 0.7)),
        "dimensions": result.get("dimensions", {}),
        "feedback": result.get("feedback", ""),
        "strengths": result.get("strengths", []),
    }


async def _refine_from_reflection(
    plan_dict: dict,
    reflection: dict,
    knowledge_titles: list[dict],
) -> dict | None:
    """Refine plan based on reflection feedback. Returns refined plan_dict or None."""
    dimensions = reflection.get("dimensions") or {}
    feedback = reflection.get("feedback", "")

    # Identify weak dimensions (score < 0.7)
    weak_dims = []
    for dim_name, dim_data in dimensions.items():
        if isinstance(dim_data, dict) and dim_data.get("score", 1.0) < 0.7:
            weak_dims.append(f"- {dim_name}: {dim_data.get('feedback', '')}")
    weak_dims_text = "\n".join(weak_dims) if weak_dims else "无特别薄弱维度"

    # Extract missing topics
    kc_dim = dimensions.get("knowledge_coverage", {})
    missing_topics = kc_dim.get("missing_topics", []) if isinstance(kc_dim, dict) else []

    title_map = {kt.get("topic_id", ""): kt.get("title", "") for kt in knowledge_titles}
    if missing_topics:
        mt_lines = [f"- {tid}: {title_map.get(tid, '未知')}" for tid in missing_topics]
        missing_topics_text = "\n".join(mt_lines)
    else:
        missing_topics_text = "无缺失知识点"

    llm = get_llm(task_type="generation")
    prompt = REFINE_BASED_ON_REFLECTION_PROMPT.format_messages(
        current_plan=json.dumps(plan_dict, ensure_ascii=False, indent=2),
        feedback=feedback,
        weak_dims_text=weak_dims_text,
        missing_topics_text=missing_topics_text,
    )

    try:
        response = await llm.ainvoke(prompt)
        refined = _parse_plan_json(response.content)
    except Exception:
        logger.exception("Refine LLM call failed")
        return None

    if refined is None:
        return None

    # Preserve metadata from original plan
    for key in ("plan_id", "version", "outline_id", "lecture_title"):
        if key in plan_dict and key not in refined:
            refined[key] = plan_dict[key]

    logger.info("Plan refined: %d objectives, %d activities",
                len(refined.get("objectives", [])), len(refined.get("activities", [])))
    return refined


# ── Node function (LangGraph) ─────────────────────────────────


async def teaching_design_node(
    state: AgentState, config: RunnableConfig | None = None,
) -> dict:
    """LangGraph node: generate or refine a teaching plan.

    Reads from state:
        user_message, course_id, teacher_id, teacher_profile,
        memory_context, teaching_plan (if refining)

    Writes to state:
        teaching_plan, knowledge_titles, messages, agent_outputs, current_agent
    """
    llm = get_llm(task_type="generation")
    user_message = state.get("user_message", "")
    course_id = state.get("course_id", "")
    teacher_id = state.get("teacher_id", "")
    teacher_profile = state.get("teacher_profile") or {}
    memory_context = state.get("memory_context", "")
    existing_plan = state.get("teaching_plan")
    similar_plans: list[dict] = []

    # Lecture / outline context
    outline_id = state.get("outline_id", "")
    lecture_title = state.get("lecture_title", "")
    teacher_topics = state.get("teacher_topics") or []
    matched_topic_ids = state.get("matched_topic_ids") or []
    lecture_description = state.get("lecture_description", "")
    class_hours = state.get("class_hours", 0)
    reference_content = state.get("reference_content", "")

    # Load course info
    syllabus = await get_course_syllabus(course_id) if course_id else None
    course_name = syllabus["course_name"] if syllabus else "未知课程"
    subject_name = syllabus["subject_name"] if syllabus else "未知学科"

    # Load teacher info (merge MySQL + state profile)
    teacher_db = await get_teacher_profile_db(teacher_id) if teacher_id else None
    teacher_name = (teacher_db or {}).get("teacher_name", "") or teacher_profile.get("name", "教师")
    teaching_style = (teacher_db or {}).get("teaching_style", "") or teacher_profile.get("teaching_style", "讲授式")
    experience_years = (teacher_db or {}).get("experience_years", 0) or teacher_profile.get("experience_years", 0)
    expertise_areas = (teacher_db or {}).get("expertise_areas", []) or teacher_profile.get("expertise_areas", [])

    # Load dynamic preferences from MongoDB profile (extracted from refine history)
    dynamic_prefs = (teacher_profile.get("preferences") or {}) if teacher_profile else {}
    pref_lines: list[str] = []
    if dynamic_prefs.get("teaching_style"):
        pref_lines.append(f"- 教学风格倾向：{dynamic_prefs['teaching_style']}")
    if dynamic_prefs.get("content_emphasis"):
        pref_lines.append(f"- 内容侧重：{dynamic_prefs['content_emphasis']}")
    if dynamic_prefs.get("interaction_style"):
        pref_lines.append(f"- 互动偏好：{dynamic_prefs['interaction_style']}")
    if dynamic_prefs.get("time_preference"):
        pref_lines.append(f"- 时间偏好：{dynamic_prefs['time_preference']}")
    if dynamic_prefs.get("content_preferences"):
        tags = dynamic_prefs["content_preferences"]
        if isinstance(tags, list):
            pref_lines.append(f"- 内容偏好标签：{', '.join(tags)}")
    dynamic_pref_text = "\n".join(pref_lines)

    # Load analytics feedback (weak points + suggestions) if available
    feedback_text = ""
    class_id = state.get("class_id", "")
    feedback = await get_latest_analytics(course_id, class_id=class_id)
    if feedback and feedback.get("weak_points"):
        weak_items = feedback["weak_points"]
        weak_str = "、".join(
            f"{wp['title']}(得分率{wp['avg_score_rate']:.0%})" for wp in weak_items
        )
        feedback_text = f"\n\n## 学情反馈（请在教案中加强以下薄弱知识点）：\n薄弱知识点：{weak_str}"
        sug = feedback.get("suggestions", {})
        if sug.get("content_suggestions"):
            feedback_text += f"\n教学建议：{'；'.join(sug['content_suggestions'])}"
        logger.info("Injecting analytics feedback: %d weak points", len(weak_items))

    enriched_memory = (memory_context or "暂无历史参考") + feedback_text

    # ── Fetch knowledge point titles from Neo4j (4.I knowledge injection) ──
    knowledge_titles: list[dict] = []
    if matched_topic_ids:
        try:
            from src.agents.tools.neo4j_tools import get_knowledge_details
            knowledge_titles = await get_knowledge_details(matched_topic_ids)
        except Exception:
            logger.debug("Failed to fetch knowledge titles from Neo4j")

    # Build lecture context block (if outline-based generation)
    lecture_context = ""
    rag_chunks: list[dict] = []
    available_chunk_ids: set[str] = set()
    if lecture_title:
        # Retrieve RAG content as structured chunks for source attribution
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
                numbered_lines = []
                for c in rag_chunks:
                    cid = c.get("chunk_id", "unknown")
                    numbered_lines.append(f"[{cid}] {c['text']}")
                reference_content = "\n\n---\n\n".join(numbered_lines)
            except Exception:
                logger.debug("RAG retrieval failed for lecture context")

        # 1) Build syllabus section from Neo4j knowledge titles
        syllabus_section = ""
        if knowledge_titles:
            syl_parts = [
                "## 教学大纲要求（参考）\n"
                "本讲按教学大纲应覆盖以下知识点，请确保每个知识点都有对应的教学目标和教学活动："
            ]
            for kt in knowledge_titles:
                tid = kt.get("topic_id", "")
                title = kt.get("title", "")
                desc = kt.get("core_competency", "") or ""
                kw_list = kt.get("keywords", [])
                kw = ", ".join(kw_list[:5]) if kw_list else ""
                line = f"- **{tid}**: {title}"
                if desc:
                    line += f"（{desc}）"
                if kw:
                    line += f" [关键词: {kw}]"
                syl_parts.append(line)
            syllabus_section = "\n".join(syl_parts)

        # 2) Build material section
        mat_parts = ["## 教师教学材料（实际内容来源）"]
        mat_parts.append(f"- 讲次标题：{lecture_title}")
        if lecture_description:
            mat_parts.append(f"- 讲次描述：{lecture_description}")
        if teacher_topics:
            mat_parts.append(f"- 教学内容：{', '.join(teacher_topics) if isinstance(teacher_topics, list) else teacher_topics}")
        if class_hours:
            mat_parts.append(f"- 计划课时：{class_hours} 课时")
        if reference_content:
            mat_parts.append(f"\n根据教师的教学材料，检索到以下相关内容：\n{reference_content[:3000]}")
        material_section = "\n".join(mat_parts)

        # 3) Combine into lecture_context
        if syllabus_section:
            lecture_context += syllabus_section + "\n\n"
        lecture_context += material_section
        if syllabus_section:
            source_attr_instruction = ""
            if available_chunk_ids:
                source_attr_instruction = (
                    '\n6. 在教案 JSON 末尾增加 "source_references" 数组，标注你引用的教材来源：\n'
                    '   [{"chunk_id": "xxx", "text_excerpt": "引用片段前20字...", "used_in": "activity_1"}]\n'
                    '   chunk_id 必须使用参考内容中方括号 [] 内的编号。'
                    '如果内容来自通用知识而非检索教材，chunk_id 标注 "general_knowledge"\n'
                    '   **重要**：方括号编号（如 [xxx_chunk_0]）只能出现在 source_references 数组中，'
                    '绝对不要在教案正文（title、objectives、activities 等）中内联引用这些编号。'
                )
            lecture_context += (
                "\n\n## 教案生成要求\n"
                "1. 以教师实际教学材料为主要内容来源设计教案\n"
                "2. 参考教学大纲要求，尽量覆盖大纲中的知识点\n"
                "3. knowledge_points 字段必须使用上述大纲中的知识点 ID（如 TP_3464cec9）\n"
                "4. 为每个知识点设计具体的教学目标（含 Bloom 层次）和至少一个教学活动\n"
                '5. 如果教学材料中未涉及大纲某个知识点，在 reflection 字段标注"大纲要求但材料未覆盖: xxx"供教师参考'
                + source_attr_instruction
            )

    # Fallback: when no lecture_title but user_message is present, use it for RAG
    if not lecture_title and user_message and not reference_content:
        try:
            from src.services.rag_service import retrieve_chunks_for_topics
            rag_chunks = await retrieve_chunks_for_topics(
                [user_message], [], course_id,
            )
            available_chunk_ids = {
                c["chunk_id"] for c in rag_chunks if c.get("chunk_id")
            }
            if rag_chunks:
                numbered_lines = [
                    f"[{c.get('chunk_id', 'unknown')}] {c['text']}"
                    for c in rag_chunks
                ]
                reference_content = "\n\n---\n\n".join(numbered_lines)
                lecture_context = (
                    f"## 参考教材内容：\n{reference_content[:3000]}\n\n"
                    '请在教案 JSON 末尾增加 "source_references" 数组，标注引用来源：\n'
                    '[{"chunk_id": "xxx", "text_excerpt": "前20字...", "used_in": "activity_1"}]\n'
                    'chunk_id 使用方括号内的编号。通用知识标注 "general_knowledge"\n'
                    '**重要**：方括号编号（如 [xxx_chunk_0]）只能出现在 source_references 中，'
                    '不要在教案正文中内联引用。'
                )
        except Exception:
            logger.debug("Fallback RAG retrieval failed")

    # Decide mode: refine vs. full generation
    if existing_plan:
        # ── Refine mode ──
        # Build optional lecture context section for refine prompts
        refine_lecture_context = ""
        if lecture_context:
            refine_lecture_context = (
                "\n## 教学大纲与教材参考（修改教案时可引用）：\n"
                + lecture_context + "\n"
            )

        reference_plans = state.get("reference_plans") or []
        if reference_plans:
            ref_parts = []
            for rp in reference_plans:
                v = rp.get("version", "?")
                summary = {k: rp[k] for k in ("title", "version", "objectives", "activities",
                            "time_allocation", "key_concepts", "assessments", "homework") if k in rp}
                ref_parts.append(f"### 版本 {v}：\n{json.dumps(summary, ensure_ascii=False, indent=2)}")
            reference_section = "\n\n".join(ref_parts)
            prompt = REFINE_PROMPT_WITH_REFS.format_messages(
                current_plan=json.dumps(existing_plan, ensure_ascii=False, indent=2),
                reference_section=reference_section,
                refine_lecture_context=refine_lecture_context,
                refine_target=user_message,
                instruction=user_message,
            )
        else:
            prompt = REFINE_PROMPT.format_messages(
                current_plan=json.dumps(existing_plan, ensure_ascii=False, indent=2),
                refine_lecture_context=refine_lecture_context,
                refine_target=user_message,
                instruction=user_message,
            )
    else:
        # ── Full generation mode ──

        # Few-shot: retrieve similar historical plans
        if lecture_title or user_message:
            similar_plans = await _retrieve_similar_plans(
                lecture_title or user_message, course_id,
            )
            if similar_plans:
                few_shot_text = "\n\n".join(
                    f"### 参考教案 {i+1}\n{p['content']}"
                    for i, p in enumerate(similar_plans)
                )
                from src.utils.text_utils import truncate_with_warning
                few_shot_text = truncate_with_warning(few_shot_text, 3000, "few_shot_text")
                lecture_context += (
                    "\n\n## 历史优秀教案参考（仅参考结构和活动设计，不要照搬内容）\n"
                    + few_shot_text
                )
                logger.info("Few-shot: injected %d similar plans", len(similar_plans))

        # Tree-of-Thought: generate variants for long lectures
        class_hours = state.get("class_hours", 2)
        if not existing_plan and class_hours >= 3 and lecture_title:
            selected = state.get("selected_variant")
            if selected is None:
                # No selection yet — generate variants
                variants = await _generate_plan_variants(lecture_context, lecture_title)
                if variants and len(variants) >= 2:
                    logger.info("ToT: generated %d plan variants", len(variants))
                    return {
                        "plan_variants": variants,
                        "current_agent": "teaching_design",
                        "agent_outputs": [{
                            "agent": "teaching_design",
                            "action": "plan_variants",
                            "output": f"已生成 {len(variants)} 个不同风格的教案方案，请选择一个方案后继续生成完整教案。",
                        }],
                    }
            elif isinstance(selected, int):
                # Teacher selected a variant — get variants from state (passed back via req.context)
                variants = state.get("plan_variants") or []
                if 0 <= selected < len(variants):
                    chosen = variants[selected]
                    lecture_context += (
                        f"\n\n## 教师选择的教案方案\n"
                        f"{json.dumps(chosen, ensure_ascii=False)}\n"
                        "请基于此方案展开完整教案。"
                    )
                    logger.info("ToT: expanding variant %d", selected)

        from src.utils.text_utils import truncate_with_warning
        lecture_context = truncate_with_warning(lecture_context, 6000, "lecture_context")
        enriched_memory = truncate_with_warning(enriched_memory, 1500, "memory_context")

        prompt = LESSON_PLAN_PROMPT.format_messages(
            teacher_name=teacher_name,
            teaching_style=teaching_style,
            experience_years=experience_years,
            expertise_areas=", ".join(expertise_areas) if isinstance(expertise_areas, list) else str(expertise_areas),
            dynamic_preferences=dynamic_pref_text if dynamic_pref_text else "",
            memory_context=enriched_memory,
            course_name=course_name,
            subject_name=subject_name,
            user_message=user_message,
            lecture_context=lecture_context,
        )

    response = await llm.ainvoke(prompt)
    plan_dict = _parse_plan_json(response.content)

    if plan_dict is None:
        # Fallback: return raw content as error
        return {
            "current_agent": "teaching_design",
            "errors": [{"agent": "teaching_design", "error": "教案 JSON 解析失败", "raw": response.content[:500]}],
            "agent_outputs": [{"agent": "teaching_design", "status": "error", "output": "教案生成格式异常，请重试"}],
        }

    # Verify source attribution chunk_ids
    if available_chunk_ids and plan_dict.get("source_references"):
        _verify_source_attribution(plan_dict, available_chunk_ids)
    plan_dict = _clean_plan_text(plan_dict)

    # ── Inline reflection loop (Full mode only) ──────────────
    if not existing_plan and plan_dict is not None:
        for attempt in range(2):
            reflection = await _reflect_plan(plan_dict, knowledge_titles)
            score = float(reflection.get("quality_score", 0.7))
            logger.info("Inline reflection attempt %d: score=%.2f", attempt + 1, score)
            if score >= 0.7:
                break
            refined = await _refine_from_reflection(plan_dict, reflection, knowledge_titles)
            if refined:
                plan_dict = refined
                if available_chunk_ids and plan_dict.get("source_references"):
                    _verify_source_attribution(plan_dict, available_chunk_ids)
                plan_dict = _clean_plan_text(plan_dict)
            else:
                break

    # Preserve plan_id on refine; continue version if prior context; new otherwise
    if existing_plan and existing_plan.get("plan_id"):
        plan_id = existing_plan["plan_id"]
        plan_dict["version"] = existing_plan.get("version", 1) + 1
    elif state.get("prior_plan_id") and state.get("prior_version"):
        plan_id = state["prior_plan_id"]
        plan_dict["version"] = state["prior_version"] + 1
    else:
        plan_id = uuid.uuid4().hex[:16]
        plan_dict["version"] = 1
    plan_dict["plan_id"] = plan_id
    plan_dict["_few_shot_injected"] = bool(similar_plans) if not existing_plan else False
    await save_plan_draft(plan_id, plan_dict)

    # Populate outline fields in plan dict
    if outline_id:
        plan_dict["outline_id"] = outline_id
    if lecture_title:
        plan_dict["lecture_title"] = lecture_title

    # Commit to MySQL — don't lose generated plan on DB failure
    db_save_failed = False
    if teacher_id and course_id:
        try:
            await commit_plan(
                plan_id=plan_id,
                course_id=course_id,
                teacher_id=teacher_id,
                plan_json=json.dumps(plan_dict, ensure_ascii=False),
                version=plan_dict.get("version", 1),
                outline_id=outline_id,
                lecture_title=lecture_title,
            )
        except Exception:
            logger.warning("Failed to commit plan %s to MySQL", plan_id, exc_info=True)
            db_save_failed = True

    # Persist plan to ChromaDB lesson_plans collection for few-shot retrieval
    try:
        from src.db.chroma import get_collection
        lp_collection = get_collection("lesson_plans")
        lp_collection.upsert(
            ids=[plan_id],
            documents=[json.dumps(plan_dict, ensure_ascii=False)],
            metadatas=[{
                "course_id": course_id,
                "lecture_title": lecture_title or plan_dict.get("title", ""),
            }],
        )
    except Exception:
        logger.debug("Failed to persist plan to ChromaDB lesson_plans")

    # Build response message
    title = plan_dict.get("title", "教案")
    activity_count = len(plan_dict.get("activities", []))
    summary = f"已为您生成教案「{title}」，包含 {activity_count} 个教学活动。"

    outputs: list[dict[str, Any]] = [
        {
            "agent": "teaching_design",
            "status": "success",
            "plan_id": plan_id,
            "output": summary,
        }
    ]
    if db_save_failed:
        outputs.append({
            "agent": "teaching_design",
            "status": "warning",
            "output": "教案已生成但保存到数据库失败，可通过草稿恢复。",
        })

    return {
        "teaching_plan": plan_dict,
        "knowledge_titles": knowledge_titles,
        "current_agent": "teaching_design",
        "agent_outputs": outputs,
    }


# ── Reflection node functions ─────────────────────────────────


async def reflect_plan_node(state: dict) -> dict:
    """Evaluate the generated plan quality and identify weaknesses.

    Thin wrapper around _reflect_plan() for use in the sub-graph.
    """
    teaching_plan = state.get("teaching_plan")
    knowledge_titles = state.get("knowledge_titles") or []
    attempts = (state.get("reflection_attempts") or 0) + 1

    if not teaching_plan:
        return {
            "reflection_score": 0.0,
            "reflection_feedback": "无教案可评估",
            "reflection_attempts": attempts,
            "reflection_dimensions": {},
        }

    result = await _reflect_plan(teaching_plan, knowledge_titles)

    score = result["quality_score"]
    dimensions = result["dimensions"]

    logger.info(
        "Reflection attempt %d: score=%.2f, kc=%.2f",
        attempts, score,
        dimensions.get("knowledge_coverage", {}).get("score", 0),
    )

    return {
        "reflection_score": score,
        "reflection_feedback": result["feedback"],
        "reflection_attempts": attempts,
        "reflection_dimensions": dimensions,
    }


async def refine_plan_node(state: dict) -> dict:
    """Refine the plan based on reflection feedback.

    Thin wrapper around _refine_from_reflection() for use in the sub-graph.
    """
    teaching_plan = state.get("teaching_plan")
    knowledge_titles = state.get("knowledge_titles") or []

    if not teaching_plan:
        return {}

    reflection = {
        "feedback": state.get("reflection_feedback", ""),
        "dimensions": state.get("reflection_dimensions") or {},
    }

    refined = await _refine_from_reflection(teaching_plan, reflection, knowledge_titles)
    if refined is None:
        return {}

    return {"teaching_plan": refined}


def route_reflection(state: dict) -> str:
    """Route after reflection: save if good enough or max attempts, else refine."""
    score = state.get("reflection_score", 0.7)
    attempts = state.get("reflection_attempts", 1)

    if score >= 0.7 or attempts >= 2:
        return "save_plan"
    return "refine_plan"


# ── Independent sub-graph ────────────────────────────────────


def build_teaching_design_graph(*, enable_reflection: bool = True) -> StateGraph:
    """Build an independent teaching design sub-graph.

    Args:
        enable_reflection: If True, include reflect/refine loop after generation.

    Flow (with reflection):
        load_memory → generate_plan → reflect_plan → route
          → save_plan → END
          → refine_plan → reflect_plan (loop)

    Flow (without reflection):
        load_memory → generate_plan → save_plan → END
    """
    from src.agents.state import TeachingDesignState
    from src.services import memory_service

    async def load_memory_node(state: TeachingDesignState) -> dict:
        """Load teacher profile, memory context, and dialogue history."""
        teacher_id = state.get("teacher_id", "")
        session_id = state.get("session_id", "")
        user_message = state.get("user_message", "")
        profile_data: dict | None = None
        memory_ctx = ""
        result: dict = {}

        if teacher_id:
            try:
                profile_data = await memory_service.load_teacher_profile(teacher_id)
            except Exception:
                logger.exception("Failed to load teacher profile")
            try:
                memory_ctx = await memory_service.load_memory_context(teacher_id, user_message)
            except Exception:
                logger.exception("Failed to load memory context")

            # Load dialogue history for cross-turn context
            if session_id:
                try:
                    messages = await memory_service.load_dialogue_messages(teacher_id, session_id)
                    if messages:
                        result["messages"] = messages
                except Exception:
                    logger.debug("Failed to load dialogue history in sub-graph")

        result["teacher_profile"] = profile_data
        result["memory_context"] = memory_ctx
        return result

    async def generate_plan_node(state: TeachingDesignState) -> dict:
        """Generate or refine a teaching plan via LLM."""
        return await teaching_design_node(state)

    async def save_plan_node(state: TeachingDesignState) -> dict:
        """Persist the generated plan and send notification."""
        teacher_id = state.get("teacher_id", "")
        teaching_plan = state.get("teaching_plan")

        if teacher_id and teaching_plan:
            try:
                from src.services.dashboard_service import invalidate_recommendations
                from src.services.notification_service import create_notification

                title = teaching_plan.get("title", "教案") if isinstance(teaching_plan, dict) else "教案"
                lec_title = teaching_plan.get("lecture_title", "") if isinstance(teaching_plan, dict) else ""
                label = f"（{lec_title}）" if lec_title else ""
                await create_notification(
                    teacher_id=teacher_id,
                    type_="agent",
                    title="教案生成完成",
                    message=f"教案「{title}」{label}已生成，可前往查看和修改。",
                    related_type="plan",
                )
                await invalidate_recommendations(teacher_id)
            except Exception:
                logger.debug("Failed to send teaching design notification")

        return {"agent_outputs": []}

    graph = StateGraph(TeachingDesignState)
    graph.add_node("load_memory", load_memory_node)
    graph.add_node("generate_plan", generate_plan_node)
    graph.add_node("save_plan", save_plan_node)
    graph.set_entry_point("load_memory")
    graph.add_edge("load_memory", "generate_plan")

    if enable_reflection:
        graph.add_node("reflect_plan", reflect_plan_node)
        graph.add_node("refine_plan", refine_plan_node)
        graph.add_edge("generate_plan", "reflect_plan")
        graph.add_conditional_edges("reflect_plan", route_reflection, {
            "save_plan": "save_plan",
            "refine_plan": "refine_plan",
        })
        graph.add_edge("refine_plan", "reflect_plan")
    else:
        graph.add_edge("generate_plan", "save_plan")

    graph.add_edge("save_plan", END)
    return graph
