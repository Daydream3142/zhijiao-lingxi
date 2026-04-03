"""RAG evaluation script.

Usage:
    # Single config evaluation
    python scripts/run_rag_eval.py --config v0_baseline --output data/eval/reports/v0_baseline.json

    # Multi-config comparison
    python scripts/run_rag_eval.py --compare --configs v0_baseline,v1_hybrid --output data/eval/reports/ablation.json

    # Faithfulness evaluation (LLM-as-judge)
    python scripts/run_rag_eval.py --eval-faithfulness --config v3_rewrite --output data/eval/reports/faith_v3.json

    # Custom dataset and top-k
    python scripts/run_rag_eval.py --config v1_hybrid --dataset data/eval/custom.json --top-k 5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Clear proxy env vars
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_key, None)

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.chroma import init_chroma  # noqa: E402
from src.db.neo4j_client import close_neo4j, init_neo4j  # noqa: E402
from src.db.redis_client import close_redis, init_redis  # noqa: E402
from src.evaluation.eval_dataset import EvalDataset  # noqa: E402
from src.evaluation.rag_evaluator import RAGEvaluator, RetrievalMetrics  # noqa: E402
from src.rag.indexer import generate_embeddings  # noqa: E402
from src.rag.retriever import EVAL_CONFIGS, RetrievalConfig, retrieve  # noqa: E402
from src.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger(__name__)


async def evaluate_single_config(
    config_name: str,
    dataset: EvalDataset,
    top_k: int = 10,
) -> dict[str, Any]:
    """Run evaluation for a single retrieval config.

    Returns:
        Dict with overall metrics, per-category metrics, and per-case details.
    """
    config = EVAL_CONFIGS.get(config_name)
    if config is None:
        raise ValueError(f"Unknown config: {config_name}. Available: {list(EVAL_CONFIGS.keys())}")

    evaluator = RAGEvaluator()
    all_metrics: list[RetrievalMetrics] = []
    category_metrics: dict[str, list[RetrievalMetrics]] = {}
    case_details: list[dict[str, Any]] = []

    for case in dataset.cases:
        # Build knowledge_point_ids from context
        topic_ids = case.context.get("topic_ids", [])

        # Run retrieval
        results = await retrieve(
            query=case.query,
            knowledge_point_ids=topic_ids if topic_ids else None,
            top_k=top_k,
            config=config,
            context=case.context if case.context else None,
        )

        # Extract texts for evaluation
        retrieved_texts = [r.get("text", "") for r in results]

        # Compute metrics
        metrics = evaluator.evaluate_retrieval(
            retrieved_texts,
            case.golden_chunk_keywords,
            query=case.query,
            embedding_func=generate_embeddings,
        )
        all_metrics.append(metrics)

        if case.category not in category_metrics:
            category_metrics[case.category] = []
        category_metrics[case.category].append(metrics)

        case_details.append({
            "case_id": case.id,
            "query": case.query,
            "category": case.category,
            "difficulty": case.difficulty,
            "num_results": len(results),
            "metrics": {
                "recall": metrics.recall,
                "precision": metrics.precision,
                "mrr": metrics.mrr,
                "ndcg_at_5": metrics.ndcg_at_5,
                "keyword_recall": metrics.keyword_recall,
                "semantic_recall": metrics.semantic_recall,
                "combined_recall": metrics.combined_recall,
            },
        })

        logger.info(
            "Case %s: recall=%.3f kw=%.3f sem=%.3f precision=%.3f mrr=%.3f ndcg@5=%.3f",
            case.id, metrics.recall, metrics.keyword_recall, metrics.semantic_recall,
            metrics.precision, metrics.mrr, metrics.ndcg_at_5,
        )

    # Compute aggregated metrics
    overall = _aggregate_metrics(all_metrics)
    per_category = {
        cat: _aggregate_metrics(m_list)
        for cat, m_list in category_metrics.items()
    }

    return {
        "config": config_name,
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "top_k": top_k,
        "num_cases": len(dataset.cases),
        "overall": overall,
        "per_category": per_category,
        "cases": case_details,
    }


def _aggregate_metrics(metrics_list: list[RetrievalMetrics]) -> dict[str, float]:
    """Compute average metrics."""
    if not metrics_list:
        return {
            "recall": 0.0, "precision": 0.0, "mrr": 0.0, "ndcg_at_5": 0.0,
            "keyword_recall": 0.0, "semantic_recall": 0.0, "combined_recall": 0.0,
        }

    n = len(metrics_list)
    return {
        "recall": round(sum(m.recall for m in metrics_list) / n, 4),
        "precision": round(sum(m.precision for m in metrics_list) / n, 4),
        "mrr": round(sum(m.mrr for m in metrics_list) / n, 4),
        "ndcg_at_5": round(sum(m.ndcg_at_5 for m in metrics_list) / n, 4),
        "keyword_recall": round(sum(m.keyword_recall for m in metrics_list) / n, 4),
        "semantic_recall": round(sum(m.semantic_recall for m in metrics_list) / n, 4),
        "combined_recall": round(sum(m.combined_recall for m in metrics_list) / n, 4),
    }


async def eval_faithfulness(
    config_name: str,
    dataset: EvalDataset,
    top_k: int = 5,
) -> dict[str, Any]:
    """Evaluate answer faithfulness and relevancy using LLM-as-judge.

    For each golden set query, retrieves top-k context with the given config,
    generates an answer via LLM, then judges faithfulness and relevancy.

    Returns:
        Dict with avg_faithfulness, avg_relevancy, and per-case details.
    """
    from src.agents.llm import get_llm
    from src.evaluation.llm_judge import LLMJudge

    config = EVAL_CONFIGS.get(config_name)
    if config is None:
        raise ValueError(f"Unknown config: {config_name}. Available: {list(EVAL_CONFIGS.keys())}")

    judge = LLMJudge()
    llm = get_llm(temperature=0.3)
    case_details: list[dict[str, Any]] = []

    for case in dataset.cases:
        topic_ids = case.context.get("topic_ids", [])

        # Retrieve context
        results = await retrieve(
            query=case.query,
            knowledge_point_ids=topic_ids if topic_ids else None,
            top_k=top_k,
            config=config,
            context=case.context if case.context else None,
        )

        context_texts = [r.get("text", "") for r in results]
        context_str = "\n\n".join(context_texts)

        # Generate answer using LLM + retrieved context
        answer_prompt = (
            f"请根据以下参考资料回答问题。只使用参考资料中的信息。\n\n"
            f"参考资料：\n{context_str}\n\n"
            f"问题：{case.query}\n\n回答："
        )
        try:
            response = await llm.ainvoke(answer_prompt)
            answer = response.content if hasattr(response, "content") else str(response)
        except Exception as e:
            logger.warning("LLM generation failed for case %s: %s", case.id, e)
            case_details.append({
                "case_id": case.id,
                "status": "error",
                "error": str(e),
            })
            continue

        # Judge faithfulness and relevancy
        faith_result = await judge.judge_faithfulness(answer, context_str)
        relev_result = await judge.judge_relevancy(answer, case.query)

        case_details.append({
            "case_id": case.id,
            "query": case.query,
            "category": case.category,
            "status": "ok",
            "faithfulness": faith_result,
            "relevancy": relev_result,
            "answer_snippet": answer[:200],
            "num_context_chunks": len(results),
        })

        logger.info(
            "Case %s: faith=%d relev=%d",
            case.id,
            faith_result.get("score", 0),
            relev_result.get("score", 0),
        )

    # Aggregate
    ok_cases = [c for c in case_details if c.get("status") == "ok"]
    faith_scores = [c["faithfulness"].get("score", 0) for c in ok_cases]
    relev_scores = [c["relevancy"].get("score", 0) for c in ok_cases]

    avg_faith = round(sum(faith_scores) / len(faith_scores), 3) if faith_scores else 0.0
    avg_relev = round(sum(relev_scores) / len(relev_scores), 3) if relev_scores else 0.0

    # Per-category breakdown
    cat_scores: dict[str, dict[str, list[int]]] = {}
    for c in ok_cases:
        cat = c.get("category", "unknown")
        cat_scores.setdefault(cat, {"faithfulness": [], "relevancy": []})
        cat_scores[cat]["faithfulness"].append(c["faithfulness"].get("score", 0))
        cat_scores[cat]["relevancy"].append(c["relevancy"].get("score", 0))

    per_category = {}
    for cat, scores in cat_scores.items():
        per_category[cat] = {
            "avg_faithfulness": round(sum(scores["faithfulness"]) / len(scores["faithfulness"]), 3),
            "avg_relevancy": round(sum(scores["relevancy"]) / len(scores["relevancy"]), 3),
            "count": len(scores["faithfulness"]),
        }

    return {
        "eval_type": "faithfulness",
        "config": config_name,
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "top_k": top_k,
        "num_cases": len(dataset.cases),
        "num_ok": len(ok_cases),
        "num_error": len(dataset.cases) - len(ok_cases),
        "overall": {
            "avg_faithfulness": avg_faith,
            "avg_relevancy": avg_relev,
            "faithfulness_pass_rate": round(
                sum(1 for s in faith_scores if s >= 4) / len(faith_scores), 3
            ) if faith_scores else 0.0,
            "relevancy_pass_rate": round(
                sum(1 for s in relev_scores if s >= 4) / len(relev_scores), 3
            ) if relev_scores else 0.0,
        },
        "per_category": per_category,
        "cases": case_details,
        "notes": (
            "v4_full evaluation skipped — CRAG was dropped in Batch 6. "
            "v4 retrieval pipeline is identical to v3. "
            "Batch 6 increments (Source Attribution + Resource quality scoring) "
            "are post-retrieval features and do not affect faithfulness metrics."
        ),
    }


async def compare_configs(
    config_names: list[str],
    dataset: EvalDataset,
    top_k: int = 10,
) -> dict[str, Any]:
    """Run evaluation for multiple configs and produce comparison."""
    results: dict[str, dict[str, Any]] = {}

    for name in config_names:
        logger.info("=== Evaluating config: %s ===", name)
        results[name] = await evaluate_single_config(name, dataset, top_k)

    # Build comparison table
    comparison: list[dict[str, Any]] = []
    for name, report in results.items():
        row: dict[str, Any] = {"config": name, **report["overall"]}
        for cat, cat_metrics in report["per_category"].items():
            for metric_name, value in cat_metrics.items():
                row[f"{cat}_{metric_name}"] = value
        comparison.append(row)

    return {
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "top_k": top_k,
        "num_cases": len(dataset.cases),
        "comparison": comparison,
        "detailed_reports": results,
    }


def print_comparison_table(comparison: list[dict[str, Any]]) -> None:
    """Print a formatted comparison table."""
    if not comparison:
        return

    # Header — detect per-category keys (e.g. "factual_recall") but exclude
    # top-level metric keys like "keyword_recall", "semantic_recall", etc.
    top_level_keys = {
        "config", "recall", "precision", "mrr", "ndcg_at_5",
        "keyword_recall", "semantic_recall", "combined_recall",
    }
    categories = set()
    for row in comparison:
        for key in row:
            if key not in top_level_keys and "_recall" in key:
                categories.add(key.rsplit("_recall", 1)[0])

    print("\n" + "=" * 80)
    print("RAG Evaluation Comparison")
    print("=" * 80)

    # Overall metrics
    print(
        f"\n{'Config':<20} {'Recall':>8} {'KW_Rec':>8} {'Sem_Rec':>8} "
        f"{'Precision':>10} {'MRR':>8} {'nDCG@5':>8}"
    )
    print("-" * 76)
    for row in comparison:
        print(
            f"{row['config']:<20} {row['recall']:>8.4f} "
            f"{row.get('keyword_recall', 0.0):>8.4f} "
            f"{row.get('semantic_recall', 0.0):>8.4f} "
            f"{row['precision']:>10.4f} "
            f"{row['mrr']:>8.4f} {row['ndcg_at_5']:>8.4f}"
        )

    # Per-category breakdown
    for cat in sorted(categories):
        print(f"\n  [{cat}]")
        print(f"  {'Config':<18} {'Recall':>8} {'Precision':>10} {'MRR':>8} {'nDCG@5':>8}")
        print("  " + "-" * 56)
        for row in comparison:
            r = row.get(f"{cat}_recall", 0.0)
            p = row.get(f"{cat}_precision", 0.0)
            m = row.get(f"{cat}_mrr", 0.0)
            n = row.get(f"{cat}_ndcg_at_5", 0.0)
            print(f"  {row['config']:<18} {r:>8.4f} {p:>10.4f} {m:>8.4f} {n:>8.4f}")

    print("\n" + "=" * 80)


def generate_ablation_report(
    comparison_data: dict[str, Any],
    output_path: Path,
) -> None:
    """Generate Markdown ablation report alongside JSON output.

    Writes to output_path.with_suffix('.md').
    Three sections:
    1. Overall metrics comparison table
    2. Per-category breakdown
    3. Component contribution analysis
    """
    md_path = output_path.with_suffix(".md")
    comparison = comparison_data.get("comparison", [])
    if not comparison:
        return

    lines: list[str] = []
    lines.append("# RAG Ablation Report")
    lines.append("")
    lines.append(f"- Generated: {comparison_data.get('timestamp', 'N/A')}")
    lines.append(f"- Top-k: {comparison_data.get('top_k', 10)}")
    lines.append(f"- Eval cases: {comparison_data.get('num_cases', 0)}")
    lines.append("")

    # ── Section 1: Overall metrics table ──
    lines.append("## 1. Overall Metrics Comparison")
    lines.append("")
    lines.append("| Config | Recall | Precision | MRR | NDCG@5 | KW Recall | Sem Recall | Delta Recall% |")
    lines.append("|--------|--------|-----------|-----|--------|-----------|------------|---------------|")

    baseline_recall = comparison[0].get("recall", 0) if comparison else 0
    for row in comparison:
        recall = row.get("recall", 0)
        delta = ((recall - baseline_recall) / baseline_recall * 100) if baseline_recall > 0 else 0
        lines.append(
            f"| {row['config']} "
            f"| {recall:.4f} "
            f"| {row.get('precision', 0):.4f} "
            f"| {row.get('mrr', 0):.4f} "
            f"| {row.get('ndcg_at_5', 0):.4f} "
            f"| {row.get('keyword_recall', 0):.4f} "
            f"| {row.get('semantic_recall', 0):.4f} "
            f"| {delta:+.1f}% |"
        )

    lines.append("")

    # ── Section 2: Per-category breakdown ──
    top_level_keys = {
        "config", "recall", "precision", "mrr", "ndcg_at_5",
        "keyword_recall", "semantic_recall", "combined_recall",
    }
    categories: set[str] = set()
    for row in comparison:
        for key in row:
            if key not in top_level_keys and "_recall" in key:
                cat = key.rsplit("_recall", 1)[0]
                # Filter out compound keys like "factual_keyword"
                if "_" not in cat or cat in ("precise_term",):
                    categories.add(cat)

    if categories:
        lines.append("## 2. Per-Category Recall Breakdown")
        lines.append("")

        for cat in sorted(categories):
            lines.append(f"### {cat}")
            lines.append("")
            lines.append("| Config | Recall | Precision | MRR | NDCG@5 |")
            lines.append("|--------|--------|-----------|-----|--------|")
            for row in comparison:
                r = row.get(f"{cat}_recall", 0)
                p = row.get(f"{cat}_precision", 0)
                m = row.get(f"{cat}_mrr", 0)
                n = row.get(f"{cat}_ndcg_at_5", 0)
                lines.append(f"| {row['config']} | {r:.4f} | {p:.4f} | {m:.4f} | {n:.4f} |")
            lines.append("")

    # ── Section 3: Component contribution analysis ──
    lines.append("## 3. Component Contribution Analysis")
    lines.append("")
    lines.append("Adjacent config diffs showing each component's impact:")
    lines.append("")

    component_names = {
        0: "BM25 Hybrid Fusion",
        1: "Reranker",
        2: "Query Rewrite",
    }

    if len(comparison) >= 2:
        lines.append("| Transition | Component | Delta Recall | Best Category |")
        lines.append("|-----------|-----------|-------------|---------------|")

        for i in range(1, len(comparison)):
            prev = comparison[i - 1]
            curr = comparison[i]
            delta_recall = curr.get("recall", 0) - prev.get("recall", 0)
            component = component_names.get(i - 1, f"Step {i}")

            # Find best category for this component
            best_cat = ""
            best_delta = -999
            for cat in sorted(categories):
                cat_delta = curr.get(f"{cat}_recall", 0) - prev.get(f"{cat}_recall", 0)
                if cat_delta > best_delta:
                    best_delta = cat_delta
                    best_cat = f"{cat} ({best_delta:+.4f})"

            lines.append(
                f"| {prev['config']} -> {curr['config']} "
                f"| {component} "
                f"| {delta_recall:+.4f} "
                f"| {best_cat} |"
            )

        lines.append("")

    # ── Section 4: v4 / CRAG note ──
    lines.append("## 4. Notes")
    lines.append("")
    lines.append(
        "> **v4_full**: Originally planned to introduce CRAG (Corrective RAG), "
        "but CRAG was dropped in Batch 6. v4 retrieval pipeline is identical to v3. "
        "Batch 6 increments are Source Attribution + Resource quality scoring — "
        "both are post-retrieval features and do not affect retrieval metrics."
    )
    lines.append("")

    md_content = "\n".join(lines)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)
    logger.info("Ablation Markdown report saved to %s", md_path)


async def main() -> None:
    """Main entry point."""
    parser = argparse.ArgumentParser(description="RAG Evaluation Script")
    parser.add_argument("--config", type=str, help="Single config name to evaluate")
    parser.add_argument("--compare", action="store_true", help="Compare multiple configs")
    parser.add_argument("--configs", type=str, help="Comma-separated config names for comparison")
    parser.add_argument("--eval-faithfulness", action="store_true", help="Run faithfulness/relevancy evaluation (LLM-as-judge)")
    parser.add_argument("--output", type=str, help="Output JSON path")
    parser.add_argument("--dataset", type=str, default="data/eval/rag_golden_set.json", help="Eval dataset path")
    parser.add_argument("--top-k", type=int, default=10, help="Top-k for retrieval")
    args = parser.parse_args()

    setup_logging()

    # Initialize services
    logger.info("Initializing services...")
    init_chroma()

    # Init BM25 index if available
    from src.rag.retriever import init_bm25_index
    await init_bm25_index()

    neo4j_ok = False
    try:
        await init_neo4j()
        neo4j_ok = True
    except Exception as e:
        logger.warning("Neo4j unavailable (%s), graph_recommend will return empty results", e)

    try:
        await init_redis()
    except Exception as e:
        logger.warning("Redis unavailable (%s), continuing without Redis", e)

    try:
        dataset = EvalDataset(args.dataset)
        logger.info("Loaded %d eval cases from %s", len(dataset.cases), args.dataset)

        if args.eval_faithfulness:
            config_name = args.config or "v3_rewrite"
            logger.info("Running faithfulness evaluation with config: %s", config_name)
            report = await eval_faithfulness(config_name, dataset, top_k=args.top_k if args.top_k != 10 else 5)
            overall = report["overall"]
            print(f"\nFaithfulness Evaluation (config={config_name})")
            print(f"  Avg Faithfulness: {overall['avg_faithfulness']:.3f}/5")
            print(f"  Avg Relevancy:    {overall['avg_relevancy']:.3f}/5")
            print(f"  Faith Pass Rate (>=4): {overall['faithfulness_pass_rate']:.1%}")
            print(f"  Relev Pass Rate (>=4): {overall['relevancy_pass_rate']:.1%}")
            for cat, cat_data in report.get("per_category", {}).items():
                print(f"  [{cat}] faith={cat_data['avg_faithfulness']:.3f} relev={cat_data['avg_relevancy']:.3f}")
        elif args.compare:
            config_names = args.configs.split(",") if args.configs else list(EVAL_CONFIGS.keys())
            report = await compare_configs(config_names, dataset, args.top_k)
            print_comparison_table(report["comparison"])
        elif args.config:
            report = await evaluate_single_config(args.config, dataset, args.top_k)
            print(f"\nOverall: {report['overall']}")
            for cat, metrics in report["per_category"].items():
                print(f"  [{cat}]: {metrics}")
        else:
            parser.error("Specify --config <name>, --compare, or --eval-faithfulness")
            return

        # Save report
        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            logger.info("Report saved to %s", output_path)

            # Generate Markdown ablation report for --compare mode
            if args.compare:
                generate_ablation_report(report, output_path)

    finally:
        if neo4j_ok:
            await close_neo4j()
        try:
            await close_redis()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
