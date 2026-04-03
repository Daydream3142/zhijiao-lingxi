"""Grading Agent: rule-based objective grading + LLM subjective grading."""

from __future__ import annotations

import json
import uuid

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph

from src.agents.llm import get_llm
from src.agents.state import AgentState
from src.agents.tools.grading_tools import exact_match_grade
from src.models.grading import (
    DimensionScores,
    GradingResult,
    QuestionGradingResult,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────

OBJECTIVE_TYPES = {"choice", "fill", "true_false"}
SUBJECTIVE_TYPES = {"short_answer", "essay"}
CONFIDENCE_REVIEW_THRESHOLD = 0.6

# Dimension weights for computing final subjective score
DIMENSION_WEIGHTS = {
    "coverage": 0.40,
    "logic": 0.25,
    "depth": 0.20,
    "expression": 0.15,
}

# ── Prompt ───────────────────────────────────────────────────

SUBJECTIVE_GRADING_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位严谨公正的阅卷专家。请根据评分标准对学生的主观题答案进行评分。

## 评分维度（权重）：
1. 关键概念覆盖度（40%）：答案是否涵盖了标准答案中的核心知识点
2. 逻辑结构（25%）：论述是否条理清晰、层次分明
3. 观点深度（20%）：是否有深入分析或独到见解
4. 表达规范（15%）：用语是否专业准确

## 题目信息：
- 题干：{question_stem}
- 标准答案：{standard_answer}
- 满分：{max_score}

## 学生答案：
{student_answer}

## 输出要求：
严格按以下 JSON 格式输出，不要添加 JSON 之外的任何文字：
{{
    "score": <得分，0到{max_score}之间的数字>,
    "dimension_scores": {{
        "coverage": <0-100>,
        "logic": <0-100>,
        "depth": <0-100>,
        "expression": <0-100>
    }},
    "deduction_reasons": ["扣分原因1", "扣分原因2"],
    "highlights": ["亮点1"],
    "confidence": <0-1 置信度>,
    "student_feedback": "面向学生的评语（50-100字）：1.做得好的方面 2.需改进的方面 3.具体建议"
}}

## 评分原则：
1. 客观公正，不因表达风格差异而不公平扣分
2. 鼓励创新观点，即使不在标准答案中但合理的观点应给分
3. confidence 低于 0.6 时标记需要人工复核
4. student_feedback 要有建设性，指出优点和改进方向"""),
    ("human", "请对以上学生答案进行评分。"),
])


SECOND_PASS_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位资深阅卷复核专家。另一位阅卷员已给出初评结果，请你独立复核。

## 题目信息：
- 题干：{question_stem}
- 标准答案：{standard_answer}
- 满分：{max_score}

## 学生答案：
{student_answer}

## 初评结果（仅供参考，请独立判断）：
- 初评得分：{first_score}
- 初评理由：{first_reasons}

## 输出要求：
严格按以下 JSON 格式输出，不要添加 JSON 之外的任何文字：
{{
    "score": <你的独立评分，0到{max_score}>,
    "confidence": <0-1 置信度>,
    "adjustment_reason": "分数调整原因（如无调整写'同意初评'）"
}}"""),
    ("human", "请进行复核评分。"),
])

CONFIDENCE_SECOND_PASS_THRESHOLD = 0.7

# ── JSON parsing ─────────────────────────────────────────────


def _parse_grading_json(raw: str) -> dict | None:
    """Extract and parse grading JSON from LLM output."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Failed to parse grading JSON (len=%d)", len(raw))
        return None


# ── Grading functions ────────────────────────────────────────


def grade_objective(
    question_id: str,
    student_answer: str,
    correct_answer: str,
    max_score: int,
    *,
    question_type: str = "choice",
) -> QuestionGradingResult:
    """Grade an objective question using rule engine."""
    score, is_correct = exact_match_grade(
        student_answer, correct_answer, max_score, question_type=question_type,
    )
    return QuestionGradingResult(
        question_id=question_id,
        student_answer=student_answer,
        score=score,
        max_score=float(max_score),
        is_correct=is_correct,
        confidence=1.0,
        needs_review=False,
        grading_method="rule",
    )


async def grade_subjective(
    question_id: str,
    stem: str,
    student_answer: str,
    correct_answer: str,
    max_score: int,
    llm: ChatOpenAI,
    *,
    grading_reference: str = "",
) -> QuestionGradingResult:
    """Grade a subjective question using LLM multi-dimension scoring."""
    if not student_answer.strip():
        return QuestionGradingResult(
            question_id=question_id,
            student_answer=student_answer,
            score=0,
            max_score=float(max_score),
            is_correct=None,
            deduction_reasons=["未作答"],
            confidence=1.0,
            needs_review=False,
            grading_method="rule",
        )

    # Enrich standard answer with reference content if available
    enriched_answer = correct_answer
    if grading_reference:
        enriched_answer += f"\n\n## 参考教材内容：\n{grading_reference[:1500]}"

    prompt = SUBJECTIVE_GRADING_PROMPT.format_messages(
        question_stem=stem,
        standard_answer=enriched_answer,
        max_score=max_score,
        student_answer=student_answer,
    )

    try:
        response = await llm.ainvoke(prompt)
    except Exception as exc:
        logger.exception("LLM grading failed for %s", question_id)
        return QuestionGradingResult(
            question_id=question_id,
            student_answer=student_answer,
            score=0,
            max_score=float(max_score),
            is_correct=None,
            deduction_reasons=[f"LLM 评分失败: {exc}"],
            confidence=0.0,
            needs_review=True,
            grading_method="llm",
        )

    parsed = _parse_grading_json(response.content)
    if parsed is None:
        return QuestionGradingResult(
            question_id=question_id,
            student_answer=student_answer,
            score=0,
            max_score=float(max_score),
            is_correct=None,
            deduction_reasons=["LLM 输出格式异常，无法解析"],
            confidence=0.0,
            needs_review=True,
            grading_method="llm",
        )

    # Extract fields with fallbacks
    score = min(float(parsed.get("score", 0)), float(max_score))
    confidence = float(parsed.get("confidence", 0.5))
    dim = parsed.get("dimension_scores", {})
    dimension_scores = DimensionScores(
        coverage=dim.get("coverage", 0),
        logic=dim.get("logic", 0),
        depth=dim.get("depth", 0),
        expression=dim.get("expression", 0),
    )

    student_feedback = parsed.get("student_feedback", "")

    result = QuestionGradingResult(
        question_id=question_id,
        student_answer=student_answer,
        score=score,
        max_score=float(max_score),
        is_correct=None,
        dimension_scores=dimension_scores,
        deduction_reasons=parsed.get("deduction_reasons", []),
        highlights=parsed.get("highlights", []),
        confidence=confidence,
        needs_review=confidence < CONFIDENCE_REVIEW_THRESHOLD,
        grading_method="llm",
        student_feedback=student_feedback,
        grading_passes=1,
    )

    # ── Second pass for low-confidence results (4.F) ──
    if confidence < CONFIDENCE_SECOND_PASS_THRESHOLD:
        second = await _grade_second_pass(
            question_id=question_id,
            stem=stem,
            student_answer=student_answer,
            correct_answer=correct_answer,
            max_score=max_score,
            llm=llm,
            first_score=score,
            first_reasons=parsed.get("deduction_reasons", []),
        )
        if second is not None:
            # Weighted merge: 40% first pass + 60% second pass
            final_score = min(result.score * 0.4 + second["score"] * 0.6, float(max_score))
            result.score = round(final_score, 1)
            result.confidence = max(confidence, second.get("confidence", confidence))
            result.grading_passes = 2
            result.needs_review = result.confidence < CONFIDENCE_REVIEW_THRESHOLD
            if second.get("adjustment_reason"):
                result.deduction_reasons.append(f"[二审] {second['adjustment_reason']}")

    return result


async def _grade_second_pass(
    *,
    question_id: str,
    stem: str,
    student_answer: str,
    correct_answer: str,
    max_score: int,
    llm: ChatOpenAI,
    first_score: float,
    first_reasons: list[str],
) -> dict | None:
    """Run a second-pass review for low-confidence grading results."""
    prompt = SECOND_PASS_PROMPT.format_messages(
        question_stem=stem,
        standard_answer=correct_answer,
        max_score=max_score,
        student_answer=student_answer,
        first_score=first_score,
        first_reasons="；".join(first_reasons) if first_reasons else "无",
    )
    try:
        response = await llm.ainvoke(prompt)
        parsed = _parse_grading_json(response.content)
        if parsed and "score" in parsed:
            return {
                "score": min(float(parsed["score"]), float(max_score)),
                "confidence": float(parsed.get("confidence", 0.5)),
                "adjustment_reason": parsed.get("adjustment_reason", ""),
            }
    except Exception:
        logger.debug("Second pass grading failed for %s", question_id)
    return None


# ── Node function (LangGraph) ────────────────────────────────


async def grading_node(
    state: AgentState, config: RunnableConfig | None = None,
) -> dict:
    """LangGraph node: grade student answers.

    This node expects grading data to be provided in the state under a
    'grading_input' key (set by the API route before invoking the graph).
    Each item has: question_id, type, stem, answer, score, student_answer.

    Writes to state:
        grading_result, current_agent, agent_outputs, errors
    """
    grading_input = state.get("grading_input", [])
    if not grading_input:
        return {
            "current_agent": "grading",
            "agent_outputs": [{"agent": "grading", "status": "skipped", "output": "无批改数据"}],
        }

    grading_reference = state.get("grading_reference", "")
    llm = get_llm(temperature=0.2)
    results: list[QuestionGradingResult] = []

    for item in grading_input:
        q_id = item.get("question_id", "")
        q_type = item.get("type", "choice")
        stem = item.get("stem", "")
        correct_answer = item.get("answer", "")
        max_score = item.get("score", 10)
        student_answer = item.get("student_answer", "")

        if q_type in OBJECTIVE_TYPES:
            result = grade_objective(
                q_id, student_answer, correct_answer, max_score, question_type=q_type,
            )
        else:
            result = await grade_subjective(
                q_id, stem, student_answer, correct_answer, max_score, llm,
                grading_reference=grading_reference,
            )
        results.append(result)

    grading_id = uuid.uuid4().hex[:16]
    grading_result = GradingResult(
        grading_id=grading_id,
        results=results,
    )
    grading_result.compute_stats()

    # Summary
    obj_count = sum(1 for r in results if r.grading_method == "rule")
    subj_count = sum(1 for r in results if r.grading_method == "llm")
    summary = (
        f"已批改 {len(results)} 道题（客观题 {obj_count}、主观题 {subj_count}），"
        f"得分 {grading_result.total_score:.0f}/{grading_result.max_total_score:.0f}"
    )
    if grading_result.needs_review_count > 0:
        summary += f"，{grading_result.needs_review_count} 道需要人工复核"

    grading_result.summary = summary

    # Invalidate analytics feedback cache — stale after new grading
    course_id = state.get("course_id", "")
    if course_id:
        try:
            from src.services.analytics_cache_service import invalidate_analytics_cache
            await invalidate_analytics_cache(course_id)
        except Exception:
            logger.debug("Failed to invalidate analytics cache after grading")

    return {
        "grading_result": grading_result.model_dump(),
        "current_agent": "grading",
        "agent_outputs": [
            {
                "agent": "grading",
                "status": "success",
                "grading_id": grading_id,
                "total_score": grading_result.total_score,
                "max_total_score": grading_result.max_total_score,
                "needs_review_count": grading_result.needs_review_count,
                "output": summary,
            }
        ],
    }


# ── Independent sub-graph ────────────────────────────────────


def build_grading_graph() -> StateGraph:
    """Build an independent grading sub-graph.

    Flow: classify → grade_objective/grade_subjective → merge → END
    """
    from src.agents.state import GradingState

    async def classify_node(state: GradingState) -> dict:
        """Classify grading items into objective and subjective."""
        grading_input = state.get("grading_input", [])
        objective_items = []
        subjective_items = []
        for item in grading_input:
            if item.get("type", "choice") in OBJECTIVE_TYPES:
                objective_items.append(item)
            else:
                subjective_items.append(item)
        return {
            "agent_outputs": [{
                "agent": "grading",
                "action": "classify",
                "objective_count": len(objective_items),
                "subjective_count": len(subjective_items),
            }],
        }

    async def grade_node(state: GradingState) -> dict:
        """Grade all items (objective by rules, subjective by LLM)."""
        grading_input = state.get("grading_input", [])
        if not grading_input:
            return {
                "agent_outputs": [{"agent": "grading", "status": "skipped", "output": "无批改数据"}],
            }

        grading_reference = state.get("grading_reference", "")
        llm = get_llm(temperature=0.2)
        results: list[QuestionGradingResult] = []

        for item in grading_input:
            q_id = item.get("question_id", "")
            q_type = item.get("type", "choice")
            stem = item.get("stem", "")
            correct_answer = item.get("answer", "")
            max_score = item.get("score", 10)
            student_answer = item.get("student_answer", "")

            if q_type in OBJECTIVE_TYPES:
                result = grade_objective(
                    q_id, student_answer, correct_answer, max_score, question_type=q_type,
                )
            else:
                result = await grade_subjective(
                    q_id, stem, student_answer, correct_answer, max_score, llm,
                    grading_reference=grading_reference,
                )
            results.append(result)

        grading_id = uuid.uuid4().hex[:16]
        grading_result = GradingResult(grading_id=grading_id, results=results)
        grading_result.compute_stats()

        obj_count = sum(1 for r in results if r.grading_method == "rule")
        subj_count = sum(1 for r in results if r.grading_method == "llm")
        summary = (
            f"已批改 {len(results)} 道题（客观题 {obj_count}、主观题 {subj_count}），"
            f"得分 {grading_result.total_score:.0f}/{grading_result.max_total_score:.0f}"
        )
        if grading_result.needs_review_count > 0:
            summary += f"，{grading_result.needs_review_count} 道需要人工复核"
        grading_result.summary = summary

        # Send notification
        teacher_id = state.get("teacher_id", "")
        if teacher_id:
            try:
                from src.services.dashboard_service import invalidate_recommendations
                from src.services.notification_service import create_notification

                await create_notification(
                    teacher_id=teacher_id,
                    type_="agent",
                    title="批改完成",
                    message=summary,
                    related_id=grading_id,
                    related_type="grading",
                )
                await invalidate_recommendations(teacher_id)
            except Exception:
                logger.debug("Failed to send grading notification")

        # Invalidate analytics feedback cache — stale after new grading
        course_id = state.get("course_id", "")
        if course_id:
            try:
                from src.services.analytics_cache_service import invalidate_analytics_cache
                await invalidate_analytics_cache(course_id)
            except Exception:
                logger.debug("Failed to invalidate analytics feedback cache")

        return {
            "grading_result": grading_result.model_dump(),
            "agent_outputs": [{
                "agent": "grading",
                "status": "success",
                "grading_id": grading_id,
                "output": summary,
            }],
        }

    graph = StateGraph(GradingState)
    graph.add_node("classify", classify_node)
    graph.add_node("grade", grade_node)
    graph.set_entry_point("classify")
    graph.add_edge("classify", "grade")
    graph.add_edge("grade", END)
    return graph
