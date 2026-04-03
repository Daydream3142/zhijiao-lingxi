"""Analytics Agent: Plan-and-Solve architecture for dynamic step selection."""

from __future__ import annotations

import json
import uuid
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.llm import get_llm
from src.agents.state import AgentState
from src.agents.tools.analytics_tools import (
    aggregate_scores,
    analyze_behavior,
    compare_progress,
    identify_weak_points,
)
from src.services.analytics_cache_service import save_analytics_feedback
from src.models.analytics import (
    BehaviorSummary,
    KnowledgePointScore,
    LearningAnalytics,
    LectureMastery,
    ProgressComparison,
    TeachingSuggestions,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Available analysis steps ─────────────────────────────────

AVAILABLE_STEPS: dict[str, str] = {
    "aggregate_scores": "成绩聚合: 从MySQL获取学生测试/作业成绩统计",
    "analyze_behavior": "行为分析: 从MongoDB获取学习行为日志、参与度",
    "compare_progress": "进度对比: 对比教学计划与实际进度",
    "identify_weak_points": "薄弱点识别: 识别得分率<0.6的知识点",
    "per_lecture_mastery": "讲次掌握度: 按讲次计算知识掌握程度",
    "trend_analysis": "趋势分析: 最近N次考试的成绩变化趋势",
    "individual_analysis": "个体分析: 针对单个学生的多维分析",
}

# ── Prompts ──────────────────────────────────────────────────

PLAN_ANALYSIS_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是教学数据分析规划专家。根据教师的问题，选择需要执行的分析步骤。

## 可用步骤：
{available_steps}

## 规则：
1. 只选择回答教师问题所必需的步骤
2. 如果教师要求"完整报告"或"学情报告"，选择全部步骤
3. 如果教师问成绩相关问题，至少包含 aggregate_scores
4. 如果教师问薄弱知识点，包含 identify_weak_points
5. per_lecture_mastery 依赖 identify_weak_points 的结果，如果选了 per_lecture_mastery 必须也选 identify_weak_points
6. 步骤间有依赖时，保持正确顺序

## 输出格式（严格JSON，不要其他文字）：
{{"steps": ["step1", "step2"], "reasoning": "简要说明为什么选这些步骤"}}"""),
    ("human", "{user_message}"),
])

ANALYTICS_SUGGESTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """你是一位教学数据分析专家。请根据班级学情数据分析结果，为教师生成教学调整建议。

## 分析数据：
{analysis_data}

## 输出要求：
严格按以下 JSON 格式输出，不要添加 JSON 之外的任何文字：
{{
    "pace_suggestion": "关于教学进度的建议",
    "content_suggestions": ["针对薄弱知识点的教学内容调整建议1", "建议2"],
    "method_suggestions": ["教学方法调整建议1", "建议2"],
    "resource_suggestions": ["补充资源建议1", "建议2"],
    "engagement_suggestions": ["提升课堂参与度的建议1", "建议2"],
    "praise": ["对班级表现好的方面给予正面评价1", "正面评价2"]
}}

注意：建议要具体到操作层面，避免空泛的建议。只针对已有数据给出建议，没有数据的维度可以省略。"""),
    ("human", "请根据以上学情数据生成教学调整建议。"),
])


# ── JSON parsing ─────────────────────────────────────────────


def _parse_json(raw: str) -> dict:
    """Extract and parse JSON from LLM output, handling markdown code blocks."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        result = json.loads(text)
        return result if isinstance(result, dict) else {}
    except json.JSONDecodeError:
        logger.warning("Failed to parse JSON (len=%d)", len(raw))
        return {}


# ── Step functions ───────────────────────────────────────────


async def _step_aggregate_scores(state: dict, results: dict) -> dict[str, Any]:
    """Step: aggregate class scores from MySQL."""
    course_id = state.get("course_id", "")
    class_id = state.get("class_id", "")
    exam_id = state.get("exam_id", "")
    try:
        return await aggregate_scores(course_id, class_id=class_id, exam_id=exam_id)
    except Exception:
        logger.exception("Failed to aggregate scores")
        return {"student_count": 0, "overall_avg": 0, "overall_max": 0,
                "overall_min": 0, "student_scores": []}


async def _step_analyze_behavior(state: dict, results: dict) -> dict[str, Any]:
    """Step: analyze learning behavior from MongoDB."""
    course_id = state.get("course_id", "")
    try:
        return await analyze_behavior(course_id)
    except Exception:
        logger.exception("Failed to analyze behavior")
        return {"total_study_minutes": 0, "avg_study_minutes_per_student": 0,
                "active_student_count": 0, "engagement_score": 0}


async def _step_compare_progress(state: dict, results: dict) -> dict[str, Any]:
    """Step: compare planned vs actual progress."""
    course_id = state.get("course_id", "")
    try:
        return await compare_progress(course_id)
    except Exception:
        logger.exception("Failed to compare progress")
        return {"planned_chapters": 0, "completed_chapters": 0,
                "planned_progress_rate": 0, "actual_progress_rate": 0, "is_behind": False}


async def _step_identify_weak_points(state: dict, results: dict) -> list[dict[str, Any]]:
    """Step: identify weak knowledge points via Neo4j + MySQL."""
    course_id = state.get("course_id", "")
    class_id = state.get("class_id", "")
    try:
        return await identify_weak_points(course_id, class_id=class_id)
    except Exception:
        logger.exception("Failed to identify weak points")
        return []


async def _step_per_lecture_mastery(state: dict, results: dict) -> list[dict[str, Any]]:
    """Step: compute per-lecture mastery. Depends on identify_weak_points."""
    course_id = state.get("course_id", "")
    weak_points_data = results.get("identify_weak_points", [])

    lecture_mastery: list[dict[str, Any]] = []
    try:
        import json as _json

        from sqlalchemy import select as sa_select

        from src.db.mysql import TeachingOutline, async_session_factory

        kp_score_map = {
            wp["topic_id"]: wp["avg_score_rate"]
            for wp in weak_points_data
            if isinstance(wp, dict)
        }

        async with async_session_factory() as sess:
            result = await sess.execute(
                sa_select(TeachingOutline)
                .where(TeachingOutline.course_id == course_id)
                .order_by(TeachingOutline.sort_order, TeachingOutline.lecture_number)
            )
            outlines = result.scalars().all()

        for ol in outlines:
            matched_ids: list[str] = []
            if ol.matched_topic_ids:
                try:
                    matched_ids = _json.loads(ol.matched_topic_ids)
                except (ValueError, TypeError):
                    pass
            if not matched_ids:
                continue
            scores = [kp_score_map[tid] for tid in matched_ids if tid in kp_score_map]
            if not scores:
                continue
            avg_rate = sum(scores) / len(scores)
            lecture_mastery.append({
                "outline_id": ol.outline_id,
                "lecture_number": ol.lecture_number,
                "lecture_title": ol.title,
                "avg_score_rate": round(avg_rate, 3),
                "topic_count": len(scores),
                "is_weak": avg_rate < 0.6,
            })
    except Exception:
        logger.debug("Failed to compute per-lecture mastery")

    return lecture_mastery


async def _step_trend_analysis(state: dict, results: dict) -> dict[str, Any]:
    """Step: analyze score trends from recent test batches."""
    course_id = state.get("course_id", "")
    try:
        from sqlalchemy import func, select

        from src.db.mysql import Test, async_session_factory

        async with async_session_factory() as session:
            # Get average score per batch (grouped by test creation date, last 5)
            result = await session.execute(
                select(
                    func.date(Test.created_at).label("batch_date"),
                    func.avg(Test.score).label("avg_score"),
                    func.count(Test.test_id).label("count"),
                )
                .where(Test.course_id == course_id, Test.is_valid.is_(True), Test.score.isnot(None))
                .group_by(func.date(Test.created_at))
                .order_by(func.date(Test.created_at).desc())
                .limit(5)
            )
            rows = result.fetchall()

        if not rows:
            return {"trend": "no_data", "batches": []}

        batches = [
            {"date": str(r.batch_date), "avg_score": round(float(r.avg_score), 1), "count": r.count}
            for r in reversed(rows)
        ]

        # Determine trend direction
        if len(batches) >= 2:
            first_avg = batches[0]["avg_score"]
            last_avg = batches[-1]["avg_score"]
            if last_avg > first_avg + 3:
                trend = "improving"
            elif last_avg < first_avg - 3:
                trend = "declining"
            else:
                trend = "stable"
        else:
            trend = "insufficient_data"

        return {"trend": trend, "batches": batches}
    except Exception:
        logger.debug("Failed to compute trend analysis")
        return {"trend": "error", "batches": []}


async def _step_individual_analysis(state: dict, results: dict) -> dict[str, Any]:
    """Step: analyze individual student performance."""
    course_id = state.get("course_id", "")
    user_message = state.get("user_message", "")

    # Extract student identifier from user message (simple heuristic)
    # In practice, would use NER or pattern matching
    student_name = ""
    for keyword in ["同学", "学生"]:
        idx = user_message.find(keyword)
        if idx > 0:
            # Take up to 4 chars before the keyword as student name
            start = max(0, idx - 4)
            candidate = user_message[start:idx].strip()
            if candidate:
                student_name = candidate
                break

    if not student_name:
        return {"status": "no_student_identified", "message": "未能从问题中识别出学生姓名"}

    try:
        from sqlalchemy import func, select

        from src.db.mysql import Student, Test, Assignment, async_session_factory

        async with async_session_factory() as session:
            # Find student by name
            result = await session.execute(
                select(Student.student_id, Student.name)
                .where(Student.name.like(f"%{student_name}%"))
                .limit(1)
            )
            student = result.first()
            if not student:
                return {"status": "not_found", "message": f"未找到名为'{student_name}'的学生"}

            # Get test scores
            test_result = await session.execute(
                select(func.avg(Test.score), func.count(Test.test_id))
                .where(Test.student_id == student.student_id, Test.course_id == course_id)
            )
            test_row = test_result.first()

            return {
                "status": "ok",
                "student_name": student.name,
                "student_id": student.student_id,
                "test_avg": round(float(test_row[0] or 0), 1),
                "test_count": test_row[1] or 0,
            }
    except Exception:
        logger.debug("Failed individual analysis for '%s'", student_name)
        return {"status": "error", "message": "个体分析查询失败"}


# ── Step function registry ───────────────────────────────────

STEP_FUNCTIONS: dict[str, Any] = {
    "aggregate_scores": _step_aggregate_scores,
    "analyze_behavior": _step_analyze_behavior,
    "compare_progress": _step_compare_progress,
    "identify_weak_points": _step_identify_weak_points,
    "per_lecture_mastery": _step_per_lecture_mastery,
    "trend_analysis": _step_trend_analysis,
    "individual_analysis": _step_individual_analysis,
}

# Default steps for full reports (backward compat)
DEFAULT_STEPS = [
    "aggregate_scores", "analyze_behavior", "compare_progress",
    "identify_weak_points", "per_lecture_mastery",
]


# ── Node: plan_analysis ──────────────────────────────────────


async def plan_analysis(state: dict) -> dict:
    """LangGraph node: plan which analysis steps to execute based on user query."""
    user_message = state.get("user_message", "")

    # If no user message or generic request, use all default steps
    if not user_message or any(kw in user_message for kw in ["完整", "报告", "学情报告", "全部"]):
        return {
            "analysis_plan": DEFAULT_STEPS[:],
            "analysis_reasoning": "用户请求完整报告，执行所有默认步骤",
        }

    # Use LLM to select steps
    try:
        llm = get_llm(task_type="intent")
        steps_text = "\n".join(f"- {k}: {v}" for k, v in AVAILABLE_STEPS.items())
        prompt = PLAN_ANALYSIS_PROMPT.format_messages(
            available_steps=steps_text,
            user_message=user_message,
        )
        response = await llm.ainvoke(prompt)
        parsed = _parse_json(response.content)

        steps = parsed.get("steps", [])
        reasoning = parsed.get("reasoning", "")

        # Validate steps
        valid_steps = [s for s in steps if s in STEP_FUNCTIONS]

        # Enforce dependency: per_lecture_mastery requires identify_weak_points
        if "per_lecture_mastery" in valid_steps and "identify_weak_points" not in valid_steps:
            idx = valid_steps.index("per_lecture_mastery")
            valid_steps.insert(idx, "identify_weak_points")

        if valid_steps:
            logger.info("Analysis plan: %s (reason: %s)", valid_steps, reasoning)
            return {
                "analysis_plan": valid_steps,
                "analysis_reasoning": reasoning,
            }
    except Exception:
        logger.exception("Failed to plan analysis, using defaults")

    # Fallback: use all default steps
    return {
        "analysis_plan": DEFAULT_STEPS[:],
        "analysis_reasoning": "规划失败，使用默认步骤",
    }


# ── Node: execute_plan ───────────────────────────────────────


async def execute_plan(state: dict) -> dict:
    """LangGraph node: execute planned analysis steps sequentially."""
    plan = state.get("analysis_plan", DEFAULT_STEPS)
    results: dict[str, Any] = {}

    for step_name in plan:
        func = STEP_FUNCTIONS.get(step_name)
        if func:
            try:
                results[step_name] = await func(state, results)
                logger.debug("Step '%s' completed", step_name)
            except Exception as e:
                logger.exception("Step '%s' failed", step_name)
                results[step_name] = {"error": str(e)}

    return {"analysis_results": results}


# ── Node: synthesize_insights ────────────────────────────────


async def synthesize_insights(state: dict) -> dict:
    """LangGraph node: synthesize analysis results into report + suggestions."""
    course_id = state.get("course_id", "")
    results = state.get("analysis_results", {})

    if not course_id:
        return {
            "current_agent": "analytics",
            "agent_outputs": [{"agent": "analytics", "status": "skipped",
                               "output": "缺少课程 ID，无法分析学情"}],
        }

    # Extract results from executed steps
    score_data = results.get("aggregate_scores", {
        "student_count": 0, "overall_avg": 0, "overall_max": 0,
        "overall_min": 0, "student_scores": [],
    })
    behavior_data = results.get("analyze_behavior", {
        "total_study_minutes": 0, "avg_study_minutes_per_student": 0,
        "active_student_count": 0, "engagement_score": 0,
    })
    progress_data = results.get("compare_progress", {
        "planned_chapters": 0, "completed_chapters": 0,
        "planned_progress_rate": 0, "actual_progress_rate": 0, "is_behind": False,
    })
    weak_points_data = results.get("identify_weak_points", [])

    # Build knowledge scores and weak points models
    kp_scores = [
        KnowledgePointScore(
            topic_id=wp["topic_id"],
            title=wp["title"],
            avg_score_rate=wp["avg_score_rate"],
            attempt_count=wp["attempt_count"],
            is_weak=wp["is_weak"],
        )
        for wp in weak_points_data
        if isinstance(wp, dict) and "topic_id" in wp
    ]
    weak_only = [kp for kp in kp_scores if kp.is_weak]

    # If no truly weak points, fall back to "attention" level points (0.6 ≤ score < 0.7)
    if not weak_only:
        attention_points = [
            wp for wp in weak_points_data
            if isinstance(wp, dict) and wp.get("level") == "attention"
        ]
        if attention_points:
            weak_only = [
                KnowledgePointScore(
                    topic_id=wp["topic_id"],
                    title=wp["title"],
                    avg_score_rate=wp["avg_score_rate"],
                    attempt_count=wp["attempt_count"],
                    is_weak=False,
                )
                for wp in attention_points
            ]

    # Lecture mastery from results
    lecture_mastery_data = results.get("per_lecture_mastery", [])
    lecture_mastery = [
        LectureMastery(
            outline_id=lm["outline_id"],
            lecture_number=lm["lecture_number"],
            lecture_title=lm["lecture_title"],
            avg_score_rate=lm["avg_score_rate"],
            topic_count=lm["topic_count"],
            is_weak=lm["is_weak"],
        )
        for lm in lecture_mastery_data
        if isinstance(lm, dict) and "outline_id" in lm
    ]

    # Generate suggestions (LLM) — only pass data from executed steps
    suggestions = TeachingSuggestions()
    analysis_summary_parts: list[str] = []

    if "aggregate_scores" in results:
        max_score_info = ""
        if score_data.get("exam_max_score"):
            max_score_info = (
                f", 试卷满分: {score_data['exam_max_score']}"
                f", 及格线: {score_data.get('pass_threshold', 60)}"
            )
        analysis_summary_parts.append(
            f"班级人数: {score_data.get('student_count', 0)}, "
            f"平均分: {score_data.get('overall_avg', 0)}{max_score_info}"
        )
    if "analyze_behavior" in results:
        analysis_summary_parts.append(
            f"课堂参与度: {behavior_data.get('engagement_score', 0)}/100"
        )
    if "compare_progress" in results:
        analysis_summary_parts.append(
            f"计划完成 {progress_data.get('planned_progress_rate', 0) * 100:.0f}%, "
            f"实际完成 {progress_data.get('actual_progress_rate', 0) * 100:.0f}%"
        )
    if "identify_weak_points" in results:
        weak_text = ", ".join(f"{wp.title}({wp.avg_score_rate:.0%})" for wp in weak_only) or "暂无"
        analysis_summary_parts.append(f"薄弱知识点: {weak_text}")
    if "trend_analysis" in results:
        trend_data = results["trend_analysis"]
        trend_map = {"improving": "上升", "declining": "下降", "stable": "稳定"}
        analysis_summary_parts.append(
            f"成绩趋势: {trend_map.get(trend_data.get('trend', ''), '未知')}"
        )
    if "individual_analysis" in results:
        ind = results["individual_analysis"]
        if ind.get("status") == "ok":
            analysis_summary_parts.append(
                f"学生 {ind.get('student_name', '')}: 平均分 {ind.get('test_avg', 0)}"
            )

    if analysis_summary_parts:
        try:
            from src.utils.text_utils import truncate_with_warning

            llm = get_llm(temperature=0.3)
            analysis_text = "\n".join(f"- {p}" for p in analysis_summary_parts)
            analysis_text = truncate_with_warning(analysis_text, 5000, "analysis_summary")
            prompt = ANALYTICS_SUGGESTION_PROMPT.format_messages(
                analysis_data=analysis_text,
            )
            response = await llm.ainvoke(prompt)
            parsed = _parse_json(response.content)
            if parsed:
                suggestions = TeachingSuggestions(
                    pace_suggestion=parsed.get("pace_suggestion", ""),
                    content_suggestions=parsed.get("content_suggestions", []),
                    method_suggestions=parsed.get("method_suggestions", []),
                    resource_suggestions=parsed.get("resource_suggestions", []),
                    engagement_suggestions=parsed.get("engagement_suggestions", []),
                    praise=parsed.get("praise", []),
                )
        except Exception:
            logger.exception("Failed to generate suggestions via LLM")

    # Build report
    report_id = uuid.uuid4().hex[:16]
    report = LearningAnalytics(
        report_id=report_id,
        course_id=course_id,
        student_count=score_data.get("student_count", 0),
        overall_avg_score=score_data.get("overall_avg", 0),
        overall_max_score=score_data.get("overall_max", 0),
        overall_min_score=score_data.get("overall_min", 0),
        pass_rate=score_data.get("pass_rate", 0),
        knowledge_scores=kp_scores,
        weak_points=weak_only,
        behavior=BehaviorSummary(
            total_study_minutes=behavior_data.get("total_study_minutes", 0),
            avg_study_minutes_per_student=behavior_data.get("avg_study_minutes_per_student", 0),
            active_student_count=behavior_data.get("active_student_count", 0),
            engagement_score=behavior_data.get("engagement_score", 0),
            homework_completion=behavior_data.get("homework_completion", 0),
            discussion_activity=behavior_data.get("discussion_activity", 0),
            self_study=behavior_data.get("self_study", 0),
        ),
        progress=ProgressComparison(
            planned_chapters=progress_data.get("planned_chapters", 0),
            completed_chapters=progress_data.get("completed_chapters", 0),
            planned_progress_rate=progress_data.get("planned_progress_rate", 0),
            actual_progress_rate=progress_data.get("actual_progress_rate", 0),
            is_behind=progress_data.get("is_behind", False),
        ),
        suggestions=suggestions,
        lecture_mastery=lecture_mastery,
    )

    # Save feedback to Redis for downstream agents
    if course_id and (weak_only or suggestions.pace_suggestion):
        weak_dicts = [{"topic_id": wp.topic_id, "title": wp.title,
                       "avg_score_rate": wp.avg_score_rate} for wp in weak_only]
        class_id = state.get("class_id", "")
        await save_analytics_feedback(
            course_id, weak_dicts, suggestions.model_dump(), class_id=class_id,
        )

    # Summary
    plan = state.get("analysis_plan", [])
    summary_parts = [f"执行了 {len(plan)} 项分析"]
    if report.student_count > 0:
        summary_parts.append(f"班级共 {report.student_count} 人")
    if report.overall_avg_score > 0:
        summary_parts.append(f"平均分 {report.overall_avg_score:.1f}")
    if weak_only:
        summary_parts.append(f"发现 {len(weak_only)} 个薄弱知识点")
    if report.progress.is_behind:
        summary_parts.append("教学进度滞后")
    report.summary = "，".join(summary_parts) + "。"

    # Send notification if teacher_id is available
    teacher_id = state.get("teacher_id", "")
    if teacher_id and report:
        try:
            from src.services.dashboard_service import invalidate_recommendations
            from src.services.notification_service import create_notification

            await create_notification(
                teacher_id=teacher_id,
                type_="agent",
                title="学情分析完成",
                message=report.summary,
                related_id=report_id,
                related_type="analytics",
            )
            await invalidate_recommendations(teacher_id)
        except Exception:
            logger.debug("Failed to send analytics notification")

    return {
        "analytics_report": report.model_dump(),
        "current_agent": "analytics",
        "agent_outputs": [
            {
                "agent": "analytics",
                "status": "success",
                "report_id": report_id,
                "student_count": report.student_count,
                "weak_point_count": len(weak_only),
                "steps_executed": plan,
                "output": report.summary,
            }
        ],
    }


# ── Backward-compatible wrapper ──────────────────────────────


async def analytics_node(
    state: AgentState, config: RunnableConfig | None = None,
) -> dict:
    """LangGraph node: backward-compatible analytics pipeline.

    Sequentially executes plan → execute → synthesize.
    """
    course_id = state.get("course_id", "")
    if not course_id:
        return {
            "current_agent": "analytics",
            "agent_outputs": [{"agent": "analytics", "status": "skipped",
                               "output": "缺少课程 ID，无法分析学情"}],
        }

    r1 = await plan_analysis(state)
    merged = {**state, **r1}
    r2 = await execute_plan(merged)
    merged.update(r2)
    r3 = await synthesize_insights(merged)
    merged.update(r3)
    return r3


# ── Independent sub-graph ────────────────────────────────────


def build_analytics_graph() -> StateGraph:
    """Build an independent analytics sub-graph.

    Flow: plan_analysis → execute_plan → synthesize_insights → END
    """
    from src.agents.state import AnalyticsState

    graph = StateGraph(AnalyticsState)
    graph.add_node("plan_analysis", plan_analysis)
    graph.add_node("execute_plan", execute_plan)
    graph.add_node("synthesize_insights", synthesize_insights)
    graph.set_entry_point("plan_analysis")
    graph.add_edge("plan_analysis", "execute_plan")
    graph.add_edge("execute_plan", "synthesize_insights")
    graph.add_edge("synthesize_insights", END)
    return graph
