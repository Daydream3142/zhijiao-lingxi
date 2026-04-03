"""Analytics tools: data aggregation from MySQL, MongoDB, Neo4j."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select

from src.db.mongodb import MongoRepository
from src.db.mysql import (
    Assignment,
    ClassStudent,
    StudentAnswer,
    StudentLearningRecord,
    Test,
    TimeTable,
    async_session_factory,
)
from src.db.neo4j_client import execute_query
from src.utils.logger import get_logger

logger = get_logger(__name__)

WEAK_THRESHOLD = 0.6  # score rate below this is considered weak
ATTENTION_THRESHOLD = 0.7  # score rate below this is "needs attention"


async def aggregate_scores(
    course_id: str, *, class_id: str = "", exam_id: str = "",
) -> dict[str, Any]:
    """Aggregate class score data from MySQL Assignment + Test tables.

    Args:
        course_id: The course to aggregate for.
        class_id: If provided, only include students in this class.
        exam_id: If provided, only include scores from this exam.

    Returns:
        Dict with overall_avg, overall_max, overall_min, student_count,
        and per-student score list.
    """
    async with async_session_factory() as session:
        # Get enrolled students — filter by class if provided
        if class_id:
            enrolled = await session.execute(
                select(ClassStudent.student_id).where(ClassStudent.class_id == class_id)
            )
        else:
            enrolled = await session.execute(
                select(TimeTable.student_id).where(TimeTable.course_id == course_id)
            )
        student_ids = [row[0] for row in enrolled.fetchall()]
        if not student_ids:
            return {
                "student_count": 0, "overall_avg": 0, "overall_max": 0,
                "overall_min": 0, "student_scores": [],
            }

        # Aggregate test scores per student
        result = await session.execute(
            select(
                Test.student_id,
                func.avg(Test.score).label("avg_score"),
                func.count(Test.test_id).label("test_count"),
            )
            .where(
                Test.course_id == course_id,
                Test.is_valid.is_(True),
                Test.score.isnot(None),
                Test.student_id.in_(student_ids),
            )
            .group_by(Test.student_id)
        )
        test_scores = {row.student_id: {"avg_score": float(row.avg_score or 0), "test_count": row.test_count}
                       for row in result.fetchall()}

        # Aggregate assignment scores per student
        result2 = await session.execute(
            select(
                Assignment.student_id,
                func.avg(Assignment.score).label("avg_score"),
                func.count(Assignment.assignment_id).label("assignment_count"),
            )
            .where(
                Assignment.course_id == course_id,
                Assignment.score.isnot(None),
                Assignment.student_id.in_(student_ids),
            )
            .group_by(Assignment.student_id)
        )
        assignment_scores = {row.student_id: {"avg_score": float(row.avg_score or 0), "count": row.assignment_count}
                            for row in result2.fetchall()}

        # Aggregate from StudentAnswer (actual grading results)
        graded_scores: dict[str, dict[str, Any]] = {}
        exam_docs: list[dict[str, Any]] = []  # retained for pass threshold calc
        try:
            repo = MongoRepository("exams")
            if exam_id:
                exam_ids = [exam_id]
                doc = await repo.find_one({"exam_id": exam_id})
                if doc:
                    exam_docs = [doc]
            else:
                exams = await repo.find_many({"course_id": course_id}, limit=100)
                exam_docs = [e for e in exams if "exam_id" in e]
                exam_ids = [e["exam_id"] for e in exam_docs]
            if exam_ids:
                graded_result = await session.execute(
                    select(
                        StudentAnswer.student_id,
                        func.avg(StudentAnswer.total_score).label("avg_score"),
                        func.count(StudentAnswer.answer_id).label("graded_count"),
                    )
                    .where(
                        StudentAnswer.exam_set_id.in_(exam_ids),
                        StudentAnswer.student_id.in_(student_ids),
                        StudentAnswer.status == "graded",
                        StudentAnswer.total_score.isnot(None),
                    )
                    .group_by(StudentAnswer.student_id)
                )
                graded_scores = {
                    row.student_id: {"avg_score": float(row.avg_score), "count": row.graded_count}
                    for row in graded_result.fetchall()
                }
        except Exception:
            logger.debug("Failed to aggregate StudentAnswer scores", exc_info=True)

        # Combine: prefer graded scores if available
        student_scores: list[dict[str, Any]] = []
        for sid in student_ids:
            t = test_scores.get(sid, {"avg_score": 0, "test_count": 0})
            a = assignment_scores.get(sid, {"avg_score": 0, "count": 0})
            g = graded_scores.get(sid)

            if g:
                # Use actual grading results as primary source
                combined = g["avg_score"]
            elif t["test_count"] or a["count"]:
                combined = (t["avg_score"] + a["avg_score"]) / 2
            else:
                combined = 0

            student_scores.append({
                "student_id": sid,
                "test_avg": t["avg_score"],
                "assignment_avg": a["avg_score"],
                "graded_avg": g["avg_score"] if g else None,
                "combined_avg": combined,
            })

        scores = [s["combined_avg"] for s in student_scores if s["combined_avg"] > 0]
        overall_avg = sum(scores) / len(scores) if scores else 0
        overall_max = max(scores) if scores else 0
        overall_min = min(scores) if scores else 0

        # Dynamic pass threshold based on exam max scores
        exam_max_scores = [
            sum(float(q.get("score", 0)) for q in doc.get("questions", []))
            for doc in exam_docs
            if doc.get("questions")
        ]
        if exam_max_scores:
            pass_threshold = (sum(exam_max_scores) / len(exam_max_scores)) * 0.6
        else:
            pass_threshold = 60  # fallback when no exam metadata
        pass_count = len([s for s in scores if s >= pass_threshold])
        pass_rate = pass_count / len(scores) if scores else 0

        avg_max = sum(exam_max_scores) / len(exam_max_scores) if exam_max_scores else None

    return {
        "student_count": len(student_ids),
        "overall_avg": round(overall_avg, 1),
        "overall_max": round(overall_max, 1),
        "overall_min": round(overall_min, 1),
        "pass_rate": round(pass_rate, 3),
        "pass_threshold": round(pass_threshold, 1),
        "exam_max_score": round(avg_max, 1) if avg_max is not None else None,
        "student_scores": student_scores,
    }


async def analyze_behavior(course_id: str) -> dict[str, Any]:
    """Analyze learning behavior from MongoDB learning_behavior_logs.

    Returns:
        Dict with total_study_minutes, avg_per_student, active_count, engagement_score.
    """
    repo = MongoRepository("learning_behavior_logs")
    logs = await repo.find_many({"course_id": course_id}, limit=1000)

    if not logs:
        return {
            "total_study_minutes": 0,
            "avg_study_minutes_per_student": 0,
            "active_student_count": 0,
            "engagement_score": 0,
        }

    student_minutes: dict[str, float] = {}
    for log in logs:
        sid = log.get("student_id", "")
        minutes = log.get("duration_minutes", 0)
        student_minutes[sid] = student_minutes.get(sid, 0) + minutes

    total = sum(student_minutes.values())
    active = len(student_minutes)
    avg = total / active if active else 0
    # Simple engagement: clamp(avg / 60 * 100, 0, 100) — 60 min = 100 score
    engagement = min(avg / 60.0 * 100, 100)

    return {
        "total_study_minutes": round(total, 1),
        "avg_study_minutes_per_student": round(avg, 1),
        "active_student_count": active,
        "engagement_score": round(engagement, 1),
    }


async def compare_progress(course_id: str) -> dict[str, Any]:
    """Compare planned vs actual course progress from MySQL.

    Uses StudentLearningRecord count of distinct knowledge_point_ids
    vs total knowledge points from Neo4j.

    Returns:
        Dict with planned_chapters, completed_chapters, rates, is_behind.
    """
    # Total knowledge points in course (from Neo4j)
    cypher = """
    MATCH (c:Course {course_id: $course_id})-[:COVERS]->(t:Topic)
    RETURN count(t) AS total_topics, collect(t.topic_id) AS topic_ids
    """
    records = await execute_query(cypher, {"course_id": course_id})
    total_topics = records[0]["total_topics"] if records else 0
    all_topic_ids = records[0]["topic_ids"] if records else []

    # Covered knowledge points (from learning records)
    async with async_session_factory() as session:
        result = await session.execute(
            select(func.count(func.distinct(StudentLearningRecord.knowledge_point_id)))
            .where(
                StudentLearningRecord.course_id == course_id,
                StudentLearningRecord.knowledge_point_id.isnot(None),
            )
        )
        completed_count = result.scalar() or 0

    planned_rate = 1.0  # full coverage planned by end of semester
    actual_rate = completed_count / total_topics if total_topics else 0

    return {
        "planned_chapters": total_topics,
        "completed_chapters": completed_count,
        "planned_progress_rate": round(planned_rate, 2),
        "actual_progress_rate": round(actual_rate, 2),
        "is_behind": actual_rate < planned_rate * 0.8,
    }


async def identify_weak_points(
    course_id: str, *, class_id: str = "",
) -> list[dict[str, Any]]:
    """Identify weak knowledge points via Neo4j + MySQL.

    A knowledge point is "weak" if its average score rate < WEAK_THRESHOLD.
    Only returns knowledge points that have actual grading data in exams.

    Args:
        course_id: The course to analyze.
        class_id: If provided, only include students in this class.

    Returns:
        List of dicts: topic_id, title, avg_score_rate, is_weak, prerequisite_chain.
    """
    # Get all topics for course
    cypher = """
    MATCH (c:Course {course_id: $course_id})-[:COVERS]->(t:Topic)
    OPTIONAL MATCH (t)-[:PREREQUISITE]->(prereq:Topic)
    RETURN t.topic_id AS topic_id,
           t.title AS title,
           t.difficulty AS difficulty,
           collect(DISTINCT prereq.title) AS prerequisite_titles
    """
    records = await execute_query(cypher, {"course_id": course_id})

    if not records:
        return []

    topic_map = {r["topic_id"]: r for r in records}

    # Get per-knowledge-point scores from learning records
    async with async_session_factory() as session:
        result = await session.execute(
            select(
                StudentLearningRecord.knowledge_point_id,
                func.count(StudentLearningRecord.record_id).label("attempt_count"),
            )
            .where(
                StudentLearningRecord.course_id == course_id,
                StudentLearningRecord.knowledge_point_id.isnot(None),
            )
            .group_by(StudentLearningRecord.knowledge_point_id)
        )
        kp_stats = {row.knowledge_point_id: row.attempt_count for row in result.fetchall()}

    # Get real score rates from grading results (with class filtering + time-ordered)
    kp_real_scores = await _kp_scores_from_grading(course_id, class_id=class_id)
    logger.info("identify_weak_points: %d KPs have real grading scores", len(kp_real_scores))

    # Build results — only include KPs that have actual grading data
    weak_points: list[dict[str, Any]] = []
    for topic_id, info in topic_map.items():
        if topic_id not in kp_real_scores:
            continue  # skip KPs not tested in any exam
        attempt_count = kp_stats.get(topic_id, 0)
        avg_score_rate = kp_real_scores[topic_id]

        is_weak = avg_score_rate < WEAK_THRESHOLD
        if is_weak:
            level = "weak"
        elif avg_score_rate < ATTENTION_THRESHOLD:
            level = "attention"
        else:
            level = "good"
        entry = {
            "topic_id": topic_id,
            "title": info.get("title", ""),
            "avg_score_rate": avg_score_rate,
            "attempt_count": attempt_count,
            "is_weak": is_weak,
            "level": level,
            "prerequisite_titles": info.get("prerequisite_titles", []),
        }
        weak_points.append(entry)

    # Sort: weak first, then by score rate ascending
    weak_points.sort(key=lambda x: (not x["is_weak"], x["avg_score_rate"]))
    return weak_points


async def _kp_scores_from_grading(
    course_id: str, *, class_id: str = "", debug: bool = False,
) -> dict[str, float] | dict[str, Any]:
    """Aggregate per-knowledge-point score rates from actual grading results.

    Exams are processed from oldest to newest. If the same knowledge point
    appears in multiple exams, the newer exam's result overwrites the older one.

    Args:
        course_id: The course to aggregate for.
        class_id: If provided, only include students in this class.
        debug: If True, return a diagnostic dict with intermediate counts.

    Returns:
        Dict mapping topic_id to average score rate (0.0 - 1.0).
        If debug=True, returns ``{"kp_scores": ..., "exam_count": ..., ...}``.
    """
    repo = MongoRepository("exams")
    exams = await repo.find_many({"course_id": course_id}, limit=100)
    exams = [e for e in exams if "exam_id" in e]
    if not exams:
        logger.warning("KP-mastery: no exams in MongoDB for course_id=%s", course_id)
        if debug:
            return {"kp_scores": {}, "exam_count": 0, "question_count": 0,
                    "questions_with_kp": 0, "graded_answer_count": 0}
        return {}
    logger.info("KP-mastery: %d exams found for course %s", len(exams), course_id)

    # Sort exams from oldest to newest so later exams overwrite earlier ones
    sorted_exams = sorted(exams, key=lambda e: e.get("created_at", ""))

    # Get student_ids for class filtering
    student_ids: list[str] = []
    if class_id:
        async with async_session_factory() as session:
            enrolled = await session.execute(
                select(ClassStudent.student_id).where(ClassStudent.class_id == class_id)
            )
            student_ids = [row[0] for row in enrolled.fetchall()]

    total_question_count = 0
    total_kp_populated = 0
    total_graded_count = 0

    # Final result: kp → score_rate (newer exam overwrites older)
    final_kp_scores: dict[str, float] = {}

    async with async_session_factory() as session:
        for exam in sorted_exams:
            exam_id = exam["exam_id"]

            # Build question → KP mapping for this exam
            exam_q_kp: dict[str, list[str]] = {}
            exam_q_max: dict[str, float] = {}
            for q in exam.get("questions", []):
                qid = q.get("question_id", "")
                if qid:
                    exam_q_kp[qid] = q.get("knowledge_point_ids", [])
                    exam_q_max[qid] = float(q.get("score", 10))

            total_question_count += len(exam_q_kp)
            total_kp_populated += sum(1 for v in exam_q_kp.values() if v)
            if not exam_q_kp:
                continue

            # Query graded answers for this exam (with class filtering)
            query = (
                select(StudentAnswer)
                .where(
                    StudentAnswer.exam_set_id == exam_id,
                    StudentAnswer.status == "graded",
                    StudentAnswer.grading_detail.isnot(None),
                )
            )
            if student_ids:
                query = query.where(StudentAnswer.student_id.in_(student_ids))

            result = await session.execute(query)
            answers = result.scalars().all()
            total_graded_count += len(answers)

            if not answers:
                continue

            # Aggregate this exam's KP scores
            kp_total: dict[str, float] = {}
            kp_max: dict[str, float] = {}
            for ans in answers:
                try:
                    if isinstance(ans.grading_detail, str):
                        detail = json.loads(ans.grading_detail)
                    elif isinstance(ans.grading_detail, dict):
                        detail = ans.grading_detail
                    else:
                        continue
                    for item in detail.get("results", []):
                        qid = item.get("question_id", "")
                        score = float(item.get("score", 0))
                        max_s = float(item.get("max_score", exam_q_max.get(qid, 10)))
                        for kp in exam_q_kp.get(qid, []):
                            kp_total[kp] = kp_total.get(kp, 0) + score
                            kp_max[kp] = kp_max.get(kp, 0) + max_s
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    logger.warning("KP-mastery: failed to parse grading_detail: %s", exc)
                    continue

            # Overwrite final scores with this exam's results
            for kp in kp_total:
                if kp_max.get(kp, 0) > 0:
                    final_kp_scores[kp] = round(kp_total[kp] / kp_max[kp], 3)

    logger.info("KP-mastery: aggregated %d knowledge points from %d exams",
                len(final_kp_scores), len(exams))

    if debug:
        return {
            "kp_scores": final_kp_scores,
            "exam_count": len(exams),
            "question_count": total_question_count,
            "questions_with_kp": total_kp_populated,
            "graded_answer_count": total_graded_count,
        }
    return final_kp_scores
