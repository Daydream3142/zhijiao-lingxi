"""Agent evaluation script.

Usage:
    # Teaching plan baseline (no reflection)
    python scripts/run_agent_eval.py --type teaching_plan --without-reflection \\
        --output data/eval/reports/agent_baseline.json

    # Grading baseline
    python scripts/run_agent_eval.py --type grading \\
        --output data/eval/reports/grading_baseline.json

    # Question generation evaluation
    python scripts/run_agent_eval.py --type questions \\
        --output data/eval/reports/question_baseline.json

    # All evaluations
    python scripts/run_agent_eval.py --type all --output data/eval/reports/agent_all.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Clear proxy env vars
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_key, None)

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation.agent_evaluator import AgentEvaluator  # noqa: E402
from src.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger(__name__)


# ── Service initialisation ──────────────────────────────────────


async def init_services() -> dict[str, bool]:
    """Initialise all required services. Returns status dict."""
    from src.db.chroma import init_chroma
    from src.db.mongodb import init_mongodb
    from src.db.mysql import init_mysql
    from src.db.neo4j_client import init_neo4j
    from src.db.redis_client import init_redis

    status: dict[str, bool] = {}

    init_chroma()
    status["chroma"] = True

    # Init BM25 index
    try:
        from src.rag.retriever import init_bm25_index
        await init_bm25_index()
        status["bm25"] = True
    except Exception as e:
        logger.warning("BM25 index unavailable: %s", e)
        status["bm25"] = False

    for name, init_fn in [
        ("mysql", init_mysql),
        ("mongodb", init_mongodb),
        ("neo4j", init_neo4j),
        ("redis", init_redis),
    ]:
        try:
            await init_fn()
            status[name] = True
        except Exception as e:
            logger.warning("%s unavailable (%s), continuing", name, e)
            status[name] = False

    return status


async def close_services(status: dict[str, bool]) -> None:
    """Close initialised services."""
    from src.db.mongodb import close_mongodb
    from src.db.mysql import close_mysql
    from src.db.neo4j_client import close_neo4j
    from src.db.redis_client import close_redis

    for name, close_fn in [
        ("mysql", close_mysql),
        ("mongodb", close_mongodb),
        ("neo4j", close_neo4j),
        ("redis", close_redis),
    ]:
        if status.get(name):
            try:
                await close_fn()
            except Exception:
                pass


# ── Teaching plan evaluation ────────────────────────────────────


async def eval_teaching_plans(
    cases: list[dict],
    evaluator: AgentEvaluator,
    with_reflection: bool = False,
    topic_title_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate teaching plan generation against golden cases."""
    from src.agents.teaching_design import build_teaching_design_graph

    graph = build_teaching_design_graph(enable_reflection=with_reflection).compile()
    results: list[dict[str, Any]] = []
    dimension_accum: dict[str, list[float]] = {}

    for case in cases:
        case_id = case["id"]
        logger.info("=== Teaching plan case: %s ===", case_id)

        outline = case.get("outline", {})
        state = {
            "user_message": case["input"],
            "course_id": "CRS001",
            "teacher_id": "TCH001",
            "session_id": f"eval_{case_id}",
            "lecture_title": outline.get("lecture_title", ""),
            "matched_topic_ids": outline.get("topic_ids", []),
            "class_hours": outline.get("class_hours", 2),
            "agent_outputs": [],
            "errors": [],
        }

        try:
            final_state = await graph.ainvoke(state)
            plan = final_state.get("teaching_plan")

            if plan is None:
                errors = final_state.get("errors", [])
                results.append({
                    "case_id": case_id,
                    "status": "error",
                    "error": f"No plan generated: {errors}",
                })
                continue

            eval_result = evaluator.evaluate_teaching_plan(
                plan, case.get("quality_expectations", {}),
                topic_title_map=topic_title_map,
            )
            results.append({
                "case_id": case_id,
                "status": "ok",
                "results": eval_result,
            })

            # Accumulate dimension scores
            for dim in [
                "bloom_coverage", "time_allocation", "activity_diversity",
                "knowledge_coverage", "objective_activity_alignment",
            ]:
                if dim in eval_result:
                    dimension_accum.setdefault(dim, []).append(eval_result[dim]["score"])

            logger.info(
                "  Case %s: overall=%.3f bloom=%.2f time=%.2f activity=%.2f",
                case_id,
                eval_result["overall_score"],
                eval_result["bloom_coverage"]["score"],
                eval_result["time_allocation"]["score"],
                eval_result["activity_diversity"]["score"],
            )

        except Exception as exc:
            logger.error("Case %s failed: %s", case_id, exc)
            results.append({
                "case_id": case_id,
                "status": "error",
                "error": traceback.format_exc(),
            })

    # Aggregate
    ok_results = [r for r in results if r["status"] == "ok"]
    overall_scores = [r["results"]["overall_score"] for r in ok_results]
    per_dimension: dict[str, dict[str, float]] = {}
    for dim, scores in dimension_accum.items():
        per_dimension[dim] = {
            "avg_score": round(sum(scores) / len(scores), 3) if scores else 0,
            "pass_rate": round(sum(1 for s in scores if s >= 0.7) / len(scores), 3) if scores else 0,
        }

    return {
        "eval_type": "teaching_plan",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "config": {"with_reflection": with_reflection},
        "num_cases": len(cases),
        "num_ok": len(ok_results),
        "num_error": len(cases) - len(ok_results),
        "overall": {
            "avg_overall_score": round(sum(overall_scores) / len(overall_scores), 3) if overall_scores else 0,
        },
        "per_dimension": per_dimension,
        "cases": results,
    }


# ── Grading evaluation ──────────────────────────────────────────


async def eval_grading(
    cases: list[dict],
    evaluator: AgentEvaluator,
) -> dict[str, Any]:
    """Evaluate AI grading against expert scores."""
    from src.agents.grading import build_grading_graph

    graph = build_grading_graph().compile()
    case_results: list[dict[str, Any]] = []
    ai_scores: list[dict] = []
    expert_scores: list[dict] = []

    for case in cases:
        case_id = case["id"]
        logger.info("=== Grading case: %s ===", case_id)

        grading_item = {
            "question_id": case_id,
            "type": case.get("question_type", "short_answer"),
            "stem": case["stem"],
            "answer": case["answer"],
            "score": case.get("score", 100),
            "student_answer": case["student_answer"],
        }

        state = {
            "course_id": "CRS001",
            "teacher_id": "TCH001",
            "grading_input": [grading_item],
            "agent_outputs": [],
            "errors": [],
        }

        try:
            final_state = await graph.ainvoke(state)
            grading_result = final_state.get("grading_result")

            if grading_result is None:
                case_results.append({
                    "case_id": case_id,
                    "status": "error",
                    "error": "No grading result",
                })
                continue

            # Extract AI score from result
            result_items = grading_result.get("results", [])
            if not result_items:
                case_results.append({
                    "case_id": case_id,
                    "status": "error",
                    "error": "Empty results list",
                })
                continue

            ai_score = result_items[0].get("score", 0)
            expert_score = case["expert_score"]
            diff = abs(ai_score - expert_score)

            ai_scores.append({
                "score": ai_score,
                "student_feedback": result_items[0].get("student_feedback", ""),
                "grading_passes": result_items[0].get("grading_passes", 1),
            })
            expert_scores.append({"score": expert_score})

            case_results.append({
                "case_id": case_id,
                "status": "ok",
                "ai_score": ai_score,
                "expert_score": expert_score,
                "diff": round(diff, 2),
                "within_5": diff <= 5,
            })

            logger.info(
                "  Case %s: AI=%.1f Expert=%.1f Diff=%.1f",
                case_id, ai_score, expert_score, diff,
            )

        except Exception as exc:
            logger.error("Case %s failed: %s", case_id, exc)
            case_results.append({
                "case_id": case_id,
                "status": "error",
                "error": traceback.format_exc(),
            })

    # Aggregate via evaluator
    ok_results = [r for r in case_results if r["status"] == "ok"]
    aggregate: dict[str, Any] = {}
    if ai_scores and expert_scores:
        aggregate = evaluator.evaluate_grading(ai_scores, expert_scores)

    return {
        "eval_type": "grading",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "config": {},
        "num_cases": len(cases),
        "num_ok": len(ok_results),
        "num_error": len(cases) - len(ok_results),
        "overall": aggregate,
        "cases": case_results,
    }


# ── Question generation evaluation ──────────────────────────────


async def eval_questions(
    cases: list[dict],
    evaluator: AgentEvaluator,
) -> dict[str, Any]:
    """Evaluate question generation quality."""
    from src.agents.question import build_question_graph

    graph = build_question_graph().compile()
    case_results: list[dict[str, Any]] = []
    all_scores: list[float] = []

    for case in cases:
        case_id = case["id"]
        logger.info("=== Question gen case: %s ===", case_id)

        topic_ids = case.get("topic_ids", [])
        state = {
            "user_message": f"请根据以下知识点出题: {case.get('lecture_title', '')}",
            "course_id": "CRS001",
            "teacher_id": "TCH001",
            "session_id": f"eval_{case_id}",
            "teaching_plan": {"knowledge_points": topic_ids},
            "lecture_title": case.get("lecture_title", ""),
            "matched_topic_ids": topic_ids,
            "knowledge_details": [],
            "knowledge_points": [{"id": tid, "name": ""} for tid in topic_ids],
            "questions": [],
            "source_chunks": {},
            "bank_questions": [],
            "outline": [],
            "weak_points": [],
            "knowledge_coverage": "",
            "use_bank": False,
            "agent_outputs": [],
            "errors": [],
        }

        try:
            final_state = await graph.ainvoke(state)
            qset = final_state.get("question_set")

            if qset is None:
                errors = final_state.get("errors", [])
                case_results.append({
                    "case_id": case_id,
                    "status": "error",
                    "error": f"No question set generated: {errors}",
                })
                continue

            questions = qset.get("questions", [])
            # Normalise Question model dicts for evaluator
            q_dicts = []
            for q in questions:
                qd = q if isinstance(q, dict) else q
                # Normalise enum values
                if hasattr(qd.get("type"), "value"):
                    qd["type"] = qd["type"].value
                q_dicts.append(qd)

            eval_result = evaluator.evaluate_question_set(q_dicts)
            case_results.append({
                "case_id": case_id,
                "status": "ok",
                "question_count": len(q_dicts),
                "results": eval_result,
            })
            all_scores.append(eval_result.get("overall_score", 0))

            logger.info(
                "  Case %s: %d questions, overall=%.3f",
                case_id, len(q_dicts), eval_result.get("overall_score", 0),
            )

        except Exception as exc:
            logger.error("Case %s failed: %s", case_id, exc)
            case_results.append({
                "case_id": case_id,
                "status": "error",
                "error": traceback.format_exc(),
            })

    ok_results = [r for r in case_results if r["status"] == "ok"]
    return {
        "eval_type": "questions",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "config": {},
        "num_cases": len(cases),
        "num_ok": len(ok_results),
        "num_error": len(cases) - len(ok_results),
        "overall": {
            "avg_overall_score": round(sum(all_scores) / len(all_scores), 3) if all_scores else 0,
        },
        "cases": case_results,
    }


# ── Analytics evaluation ────────────────────────────────────────

ANALYTICS_TEST_QUERIES = [
    {"query": "为什么这个班最近成绩下滑", "expected_max_steps": 3},
    {"query": "张三最近表现怎么样", "expected_max_steps": 2},
    {"query": "给我看完整的学情报告", "expected_max_steps": 7},
    {"query": "哪些知识点掌握最差", "expected_max_steps": 2},
    {"query": "学生参与度怎么样", "expected_max_steps": 2},
]


async def eval_analytics(
    evaluator: AgentEvaluator,
) -> dict[str, Any]:
    """Evaluate analytics Plan-and-Solve step selection efficiency."""
    from src.agents.analytics import plan_analysis

    case_results: list[dict[str, Any]] = []
    total_steps = 0

    for i, test in enumerate(ANALYTICS_TEST_QUERIES):
        case_id = f"analytics_{i+1}"
        query = test["query"]
        expected_max = test["expected_max_steps"]
        logger.info("=== Analytics case: %s — %s ===", case_id, query)

        state = {
            "user_message": query,
            "course_id": "CRS001",
        }

        try:
            result = await plan_analysis(state)
            plan = result.get("analysis_plan", [])
            reasoning = result.get("analysis_reasoning", "")
            step_count = len(plan)
            total_steps += step_count
            within_budget = step_count <= expected_max

            case_results.append({
                "case_id": case_id,
                "status": "ok",
                "query": query,
                "plan": plan,
                "step_count": step_count,
                "expected_max_steps": expected_max,
                "within_budget": within_budget,
                "reasoning": reasoning,
            })

            logger.info(
                "  Case %s: %d steps (max %d), within_budget=%s, plan=%s",
                case_id, step_count, expected_max, within_budget, plan,
            )

        except Exception as exc:
            logger.error("Case %s failed: %s", case_id, exc)
            case_results.append({
                "case_id": case_id,
                "status": "error",
                "query": query,
                "error": traceback.format_exc(),
            })

    ok_results = [r for r in case_results if r["status"] == "ok"]
    avg_steps = total_steps / len(ok_results) if ok_results else 0
    within_budget_rate = (
        sum(1 for r in ok_results if r.get("within_budget")) / len(ok_results)
        if ok_results else 0
    )

    return {
        "eval_type": "analytics",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "config": {"queries": len(ANALYTICS_TEST_QUERIES)},
        "num_cases": len(ANALYTICS_TEST_QUERIES),
        "num_ok": len(ok_results),
        "num_error": len(ANALYTICS_TEST_QUERIES) - len(ok_results),
        "overall": {
            "avg_steps": round(avg_steps, 2),
            "within_budget_rate": round(within_budget_rate, 3),
            "target_avg_steps": 5,
            "pass": avg_steps < 5,
        },
        "cases": case_results,
    }


# ── Terminal summary ────────────────────────────────────────────


def print_summary(report: dict[str, Any]) -> None:
    """Print formatted evaluation summary to terminal."""
    eval_type = report.get("eval_type", "unknown")
    print(f"\n{'=' * 60}")
    print(f"Agent Evaluation: {eval_type}")
    print(f"{'=' * 60}")
    print(f"Cases: {report['num_ok']}/{report['num_cases']} succeeded")

    overall = report.get("overall", {})
    if eval_type == "teaching_plan":
        print(f"Avg Overall Score: {overall.get('avg_overall_score', 0):.3f}")
        per_dim = report.get("per_dimension", {})
        if per_dim:
            print(f"\n{'Dimension':<35} {'Avg Score':>10} {'Pass Rate':>10}")
            print("-" * 57)
            for dim, stats in per_dim.items():
                print(f"  {dim:<33} {stats['avg_score']:>10.3f} {stats['pass_rate']:>10.1%}")

    elif eval_type == "grading":
        if "error" not in overall:
            print(f"MAE: {overall.get('mae', 0):.2f}")
            print(f"Max Diff: {overall.get('max_diff', 0):.2f}")
            print(f"Within 5 pts: {overall.get('within_5_points_rate', 0):.1%}")
            print(f"Feedback Completeness: {overall.get('feedback_completeness', 0):.1%}")
        cases = report.get("cases", [])
        ok_cases = [c for c in cases if c.get("status") == "ok"]
        if ok_cases:
            print(f"\n{'Case':<20} {'AI':>6} {'Expert':>8} {'Diff':>6} {'OK?':>5}")
            print("-" * 47)
            for c in ok_cases:
                mark = "Y" if c.get("within_5") else "N"
                print(f"  {c['case_id']:<18} {c['ai_score']:>6.1f} {c['expert_score']:>8.1f} {c['diff']:>6.1f} {mark:>5}")

    elif eval_type == "questions":
        print(f"Avg Overall Score: {overall.get('avg_overall_score', 0):.3f}")

    elif eval_type == "analytics":
        print(f"Avg Steps: {overall.get('avg_steps', 0):.2f} (target < {overall.get('target_avg_steps', 5)})")
        print(f"Within Budget Rate: {overall.get('within_budget_rate', 0):.1%}")
        print(f"Pass: {'YES' if overall.get('pass') else 'NO'}")
        cases = report.get("cases", [])
        ok_cases = [c for c in cases if c.get("status") == "ok"]
        if ok_cases:
            print(f"\n{'Case':<20} {'Steps':>6} {'Max':>5} {'OK?':>5} {'Plan'}")
            print("-" * 70)
            for c in ok_cases:
                mark = "Y" if c.get("within_budget") else "N"
                plan_str = ", ".join(c.get("plan", []))
                print(f"  {c['case_id']:<18} {c['step_count']:>6} {c['expected_max_steps']:>5} {mark:>5} {plan_str}")

    print(f"\n{'=' * 60}")


# ── Main ────────────────────────────────────────────────────────


async def main() -> None:
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Agent Evaluation Script")
    parser.add_argument(
        "--type",
        type=str,
        choices=["teaching_plan", "grading", "questions", "analytics", "all"],
        required=True,
        help="Evaluation type",
    )
    parser.add_argument("--with-reflection", action="store_true", default=False)
    parser.add_argument("--without-reflection", action="store_true", default=False)
    parser.add_argument("--output", type=str, help="Output JSON path")
    parser.add_argument(
        "--dataset",
        type=str,
        default="data/eval/agent_golden_set.json",
        help="Golden set path",
    )
    args = parser.parse_args()

    setup_logging()

    # Load golden set
    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        print(f"Dataset not found: {dataset_path}")
        sys.exit(1)

    with open(dataset_path, encoding="utf-8") as f:
        golden_set = json.load(f)

    logger.info("Loaded golden set v%s from %s", golden_set.get("version"), dataset_path)

    # Init services
    logger.info("Initialising services...")
    status = await init_services()
    logger.info("Service status: %s", status)

    evaluator = AgentEvaluator()
    reports: list[dict[str, Any]] = []

    # Load topic_id → title mapping from Neo4j for knowledge_coverage fuzzy match
    topic_title_map: dict[str, str] = {}
    if status.get("neo4j"):
        try:
            from src.db.neo4j_client import execute_query
            records = await execute_query(
                "MATCH (t:Topic) RETURN t.topic_id AS id, t.title AS title",
            )
            topic_title_map = {
                r["id"]: r["title"] for r in records if r.get("id") and r.get("title")
            }
            logger.info("Loaded %d topic title mappings from Neo4j", len(topic_title_map))
        except Exception as e:
            logger.warning("Failed to load topic titles from Neo4j: %s", e)

    try:
        eval_type = args.type
        with_reflection = args.with_reflection and not args.without_reflection

        if eval_type in ("teaching_plan", "all"):
            cases = golden_set.get("teaching_plans", [])
            logger.info("Running teaching plan evaluation (%d cases)...", len(cases))
            report = await eval_teaching_plans(
                cases, evaluator, with_reflection,
                topic_title_map=topic_title_map or None,
            )
            reports.append(report)
            print_summary(report)

        if eval_type in ("grading", "all"):
            cases = golden_set.get("grading_cases", [])
            logger.info("Running grading evaluation (%d cases)...", len(cases))
            report = await eval_grading(cases, evaluator)
            reports.append(report)
            print_summary(report)

        if eval_type in ("questions", "all"):
            cases = golden_set.get("question_generation_cases", [])
            logger.info("Running question generation evaluation (%d cases)...", len(cases))
            report = await eval_questions(cases, evaluator)
            reports.append(report)
            print_summary(report)

        if eval_type in ("analytics", "all"):
            logger.info("Running analytics Plan-and-Solve evaluation...")
            report = await eval_analytics(evaluator)
            reports.append(report)
            print_summary(report)

        # Save report
        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            # If single type, save single report; if all, save list
            save_data = reports[0] if len(reports) == 1 else reports
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(save_data, f, ensure_ascii=False, indent=2)
            logger.info("Report saved to %s", output_path)

    finally:
        await close_services(status)


if __name__ == "__main__":
    asyncio.run(main())
