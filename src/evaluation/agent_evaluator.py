"""Agent output quality evaluator -- covers teaching plans, questions, and grading."""

from __future__ import annotations

import json
import re
from typing import Any


def _fuzzy_contains(text: str, keyword: str) -> bool:
    """Check if *keyword* appears in *text* after stripping punctuation/spaces."""
    clean_text = re.sub(r'[\s\u3000·.，。、\-]', '', text.lower())
    clean_kw = re.sub(r'[\s\u3000·.，。、\-]', '', keyword.lower())
    return clean_kw in clean_text


class AgentEvaluator:
    """Rule-based evaluator: no LLM dependency, deterministic and repeatable."""

    # ===================================================================
    # Teaching plan evaluation (7 dimensions)
    # ===================================================================

    def evaluate_teaching_plan(
        self,
        plan: dict,
        expectations: dict,
        topic_title_map: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Evaluate teaching plan quality across 7 dimensions.

        Args:
            plan: Generated teaching plan dict.
            expectations: Expected quality criteria, e.g.::

                {
                    "min_bloom_levels": 3,
                    "max_lecture_ratio": 0.5,
                    "required_methods": ["case_study", "discussion"],
                    "required_topics": ["TP_xxx", "TP_yyy"],
                    "class_hours": 2,
                }
            topic_title_map: Optional mapping of topic_id → title for fuzzy matching.

        Returns:
            Dict with per-dimension results and overall_score.
        """
        results: dict[str, Any] = {}

        # 1. Bloom level coverage
        objectives = plan.get("objectives", [])
        bloom_levels = set(
            o.get("bloom_level", "") for o in objectives if o.get("bloom_level")
        )
        higher_order = bloom_levels & {"apply", "analyze", "evaluate", "create"}
        min_expected = expectations.get("min_bloom_levels", 3)
        results["bloom_coverage"] = {
            "levels_found": sorted(bloom_levels),
            "higher_order_count": len(higher_order),
            "min_expected": min_expected,
            "score": min(len(bloom_levels) / max(min_expected, 1), 1.0),
            "pass": len(bloom_levels) >= min_expected,
        }

        # 2. Time allocation
        time_alloc = plan.get("time_allocation", {})
        total = time_alloc.get("total_minutes", 90)
        lecture = time_alloc.get("lecture_minutes", total)
        lecture_ratio = lecture / total if total > 0 else 1.0
        max_ratio = expectations.get("max_lecture_ratio", 0.5)
        results["time_allocation"] = {
            "lecture_ratio": round(lecture_ratio, 2),
            "max_allowed": max_ratio,
            "score": max(1.0 - max(lecture_ratio - max_ratio, 0) / max_ratio, 0),
            "pass": lecture_ratio <= max_ratio,
        }

        # 3. Activity diversity
        activities = plan.get("activities", [])
        methods = set(a.get("method", "") for a in activities if a.get("method"))
        results["activity_diversity"] = {
            "methods_found": sorted(methods),
            "count": len(methods),
            "score": min(len(methods) / 3, 1.0),
            "pass": len(methods) >= 2,
        }

        # 4. Knowledge point coverage
        plan_topics = set(plan.get("knowledge_points", []))
        required_topics = set(expectations.get("required_topics", []))

        # Pass 1: exact ID match (original logic)
        covered = plan_topics & required_topics

        # Pass 2: title fuzzy match if topic_title_map provided
        if topic_title_map and len(covered) < len(required_topics):
            plan_text = json.dumps(plan, ensure_ascii=False)
            for topic_id in required_topics - covered:
                title = topic_title_map.get(topic_id, "")
                if title and _fuzzy_contains(plan_text, title):
                    covered.add(topic_id)

        results["knowledge_coverage"] = {
            "required": sorted(required_topics),
            "covered": sorted(covered),
            "missing": sorted(required_topics - covered),
            "score": len(covered) / max(len(required_topics), 1),
            "pass": len(covered) == len(required_topics),
        }

        # 5. Objective-activity alignment
        obj_kps: set[str] = set()
        for o in objectives:
            obj_kps.update(o.get("knowledge_point_ids", []))
        act_kps: set[str] = set()
        for a in activities:
            act_kps.update(a.get("knowledge_point_ids", a.get("related_topics", [])))
        alignment = len(obj_kps & act_kps) / max(len(obj_kps), 1)
        results["objective_activity_alignment"] = {
            "objective_topics": sorted(obj_kps),
            "activity_topics": sorted(act_kps),
            "score": round(alignment, 2),
            "pass": alignment >= 0.7,
        }

        # 6. Few-shot injection (Batch 4 forward-compat)
        results["few_shot_used"] = {
            "used": plan.get("_few_shot_injected", False),
            "score": 1.0 if plan.get("_few_shot_injected") else 0.5,
        }

        # 7. Source attribution (Batch 6 forward-compat)
        refs = plan.get("source_references", [])
        verified = [r for r in refs if r.get("verified", False)]
        results["source_attribution"] = {
            "total_refs": len(refs),
            "verified_refs": len(verified),
            "score": len(verified) / max(len(refs), 1) if refs else 0,
        }

        # Overall: mean of core 5 dimensions
        core_scores = [
            results["bloom_coverage"]["score"],
            results["time_allocation"]["score"],
            results["activity_diversity"]["score"],
            results["knowledge_coverage"]["score"],
            results["objective_activity_alignment"]["score"],
        ]
        results["overall_score"] = round(sum(core_scores) / len(core_scores), 3)

        return results

    # ===================================================================
    # Question set evaluation (6 dimensions)
    # ===================================================================

    def evaluate_question_set(
        self, questions: list[dict], expectations: dict | None = None,
    ) -> dict[str, Any]:
        """Evaluate question set quality across 6 dimensions.

        Args:
            questions: List of question dicts with type, answer, explanation, etc.
            expectations: Optional expected criteria.

        Returns:
            Dict with per-dimension results and overall_score (weighted).
        """
        expectations = expectations or {}
        n = len(questions)
        if n == 0:
            return {"error": "empty question set", "overall_score": 0}

        results: dict[str, Any] = {}

        # 1. Answer completeness
        has_answer = sum(1 for q in questions if q.get("answer"))
        results["answer_completeness"] = {
            "has_answer": has_answer,
            "total": n,
            "score": has_answer / n,
        }

        # 2. Explanation completeness
        has_explanation = sum(1 for q in questions if q.get("explanation"))
        results["explanation_completeness"] = {
            "has_explanation": has_explanation,
            "total": n,
            "score": has_explanation / n,
        }

        # 3. Choice option quality
        choice_qs = [q for q in questions if q.get("type") == "choice"]
        valid_choice = sum(
            1 for q in choice_qs if q.get("options") and len(q["options"]) >= 4
        )
        results["choice_option_quality"] = {
            "valid": valid_choice,
            "total_choice": len(choice_qs),
            "score": valid_choice / max(len(choice_qs), 1),
        }

        # 4. Difficulty distribution
        diff_dist: dict[str, int] = {}
        for q in questions:
            d = q.get("difficulty", "unknown")
            diff_dist[d] = diff_dist.get(d, 0) + 1
        has_variety = len(diff_dist) >= 2
        results["difficulty_distribution"] = {
            "distribution": diff_dist,
            "has_variety": has_variety,
            "score": 1.0 if has_variety else 0.5,
        }

        # 5. Source attribution (Batch 6 forward-compat)
        has_source = sum(1 for q in questions if q.get("source_chunk_ids"))
        results["source_attribution"] = {
            "has_source": has_source,
            "total": n,
            "score": has_source / n,
        }

        # 6. Reflection flags (Batch 4 forward-compat)
        flagged = sum(1 for q in questions if q.get("needs_regeneration"))
        results["reflection_flags"] = {
            "flagged_count": flagged,
            "total": n,
            "flag_rate": round(flagged / n, 3),
        }

        # Weighted overall: 0.3 + 0.2 + 0.2 + 0.1 + 0.2
        results["overall_score"] = round(
            results["answer_completeness"]["score"] * 0.3
            + results["explanation_completeness"]["score"] * 0.2
            + results["choice_option_quality"]["score"] * 0.2
            + results["difficulty_distribution"]["score"] * 0.1
            + results["source_attribution"]["score"] * 0.2,
            3,
        )

        return results

    # ===================================================================
    # Grading evaluation (5 dimensions)
    # ===================================================================

    def evaluate_grading(
        self, ai_results: list[dict], expert_results: list[dict],
    ) -> dict[str, Any]:
        """Compare AI grading against expert grading.

        Args:
            ai_results: List of dicts with at least ``score`` key.
            expert_results: List of dicts with at least ``score`` key.

        Returns:
            Dict with MAE, max_diff, within-5-rate, and forward-compat metrics.
        """
        if (
            not ai_results
            or not expert_results
            or len(ai_results) != len(expert_results)
        ):
            return {"error": "data mismatch", "sample_count": 0}

        diffs = [
            abs(a["score"] - e["score"]) for a, e in zip(ai_results, expert_results)
        ]
        n = len(diffs)

        mae = sum(diffs) / n
        max_diff = max(diffs)
        within_5 = sum(1 for d in diffs if d <= 5) / n

        # Batch 4 forward-compat: two-pass count
        two_pass = sum(1 for r in ai_results if r.get("grading_passes", 1) >= 2)

        # Batch 4 forward-compat: feedback completeness
        has_feedback = sum(
            1 for r in ai_results
            if r.get("student_feedback") and len(r["student_feedback"]) >= 20
        )

        return {
            "mae": round(mae, 2),
            "max_diff": round(max_diff, 2),
            "within_5_points_rate": round(within_5, 3),
            "two_pass_count": two_pass,
            "two_pass_rate": round(two_pass / n, 3),
            "feedback_completeness": round(has_feedback / n, 3),
            "sample_count": n,
        }
