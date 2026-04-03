"""Batch grading service: background grading of student answers."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from src.db.mongodb import get_mongo_db
from src.db.mysql import StudentAnswer, async_session_factory
from src.db.redis_client import get_redis
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Redis key prefix and TTL
BATCH_KEY_PREFIX = "batch_grade:"
BATCH_TTL = 86400  # 24h


async def start_batch_grading(
    task_id: str, exam_set_id: str, teacher_id: str,
) -> None:
    """Start batch grading of all pending answers for an exam set.

    Runs in background, updating Redis progress hash.

    Args:
        task_id: Unique task ID for progress tracking.
        exam_set_id: Exam set to grade.
        teacher_id: Teacher initiating the grading.
    """
    from src.agents.grading import grading_node
    from src.agents.tracing import build_trace_config

    redis = get_redis()
    key = f"{BATCH_KEY_PREFIX}{task_id}"

    # Load pending answers
    async with async_session_factory() as session:
        result = await session.execute(
            select(StudentAnswer).where(
                StudentAnswer.exam_set_id == exam_set_id,
                StudentAnswer.status == "pending",
            )
        )
        pending_answers = result.scalars().all()

    total = len(pending_answers)
    await redis.hset(key, mapping={
        "task_id": task_id,
        "exam_set_id": exam_set_id,
        "teacher_id": teacher_id,
        "total": str(total),
        "completed": "0",
        "failed": "0",
        "status": "running",
    })
    await redis.expire(key, BATCH_TTL)

    if total == 0:
        await redis.hset(key, "status", "completed")
        return

    # Load exam questions from MongoDB
    db = get_mongo_db()
    exam = await db["exams"].find_one({"exam_id": exam_set_id}, {"_id": 0})
    if not exam:
        await redis.hset(key, mapping={"status": "failed", "error": "试卷不存在"})
        return

    questions = exam.get("questions", [])
    question_map = {q.get("question_id", ""): q for q in questions}

    # Retrieve RAG context once for all answers (same exam = same outline)
    grading_reference = ""
    outline_id = exam.get("outline_id", "")
    course_id = exam.get("course_id", "")
    if outline_id:
        try:
            from src.services.outline_service import get_outline_by_id
            from src.services.rag_service import retrieve_content_for_topics

            outline = await get_outline_by_id(outline_id, teacher_id)
            if outline:
                teacher_topics = (
                    outline.get("topics_text", "").split("\n")
                    if outline.get("topics_text")
                    else []
                )
                matched_ids = outline.get("matched_topic_ids", "")
                if isinstance(matched_ids, str) and matched_ids:
                    matched_topic_ids = json.loads(matched_ids)
                elif isinstance(matched_ids, list):
                    matched_topic_ids = matched_ids
                else:
                    matched_topic_ids = []
                grading_reference = await retrieve_content_for_topics(
                    teacher_topics, matched_topic_ids, course_id,
                )
        except Exception:
            logger.debug("Failed to load grading reference for batch")

    completed = 0
    failed = 0

    for answer_row in pending_answers:
        try:
            student_answers = json.loads(answer_row.answers)

            # Build grading input
            grading_input = []
            for q_id, q_data in question_map.items():
                student_ans = student_answers.get(q_id, "")
                grading_input.append({
                    "question_id": q_id,
                    "type": q_data.get("type", "choice"),
                    "stem": q_data.get("stem", ""),
                    "answer": q_data.get("answer", ""),
                    "score": q_data.get("score", 10),
                    "student_answer": student_ans,
                })

            state = {
                "user_message": "批量批改",
                "teacher_id": teacher_id,
                "course_id": course_id,
                "session_id": uuid.uuid4().hex[:16],
                "grading_input": grading_input,
                "grading_reference": grading_reference,
                "agent_outputs": [],
                "errors": [],
            }
            trace_config = build_trace_config(
                teacher_id=teacher_id,
                session_id=state["session_id"],
                intent="batch_grade",
                run_name="batch-grading",
            )

            result = await grading_node(state, config=trace_config)

            grading_result = result.get("grading_result")
            if grading_result:
                # Update answer record
                async with async_session_factory() as session:
                    async with session.begin():
                        db_result = await session.execute(
                            select(StudentAnswer).where(
                                StudentAnswer.answer_id == answer_row.answer_id
                            )
                        )
                        answer = db_result.scalar_one_or_none()
                        if answer:
                            answer.total_score = grading_result.get("total_score", 0)
                            answer.grading_detail = json.dumps(
                                grading_result, ensure_ascii=False
                            )
                            answer.graded_by = "ai"
                            answer.graded_at = datetime.now(timezone.utc)
                            answer.status = "graded"
                completed += 1
            else:
                failed += 1
        except Exception:
            logger.exception("Batch grading failed for answer %s", answer_row.answer_id)
            failed += 1

        await redis.hset(key, mapping={
            "completed": str(completed),
            "failed": str(failed),
        })

    await redis.hset(key, "status", "completed")
    logger.info("Batch grading %s done: %d/%d completed, %d failed", task_id, completed, total, failed)


async def get_batch_progress(task_id: str) -> dict:
    """Get batch grading progress from Redis.

    Args:
        task_id: Task ID.

    Returns:
        Progress dict with total, completed, failed, status.
    """
    redis = get_redis()
    key = f"{BATCH_KEY_PREFIX}{task_id}"
    data = await redis.hgetall(key)
    if not data:
        return {"task_id": task_id, "status": "not_found"}
    return {
        "task_id": task_id,
        "exam_set_id": data.get("exam_set_id", ""),
        "total": int(data.get("total", 0)),
        "completed": int(data.get("completed", 0)),
        "failed": int(data.get("failed", 0)),
        "status": data.get("status", "unknown"),
    }
