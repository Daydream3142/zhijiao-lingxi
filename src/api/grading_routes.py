"""Grading management API routes: answer CRUD, AI grading, batch grading."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mongodb import get_mongo_db
from src.db.mysql import StudentAnswer, get_async_session
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import grading_batch_service
from src.utils.logger import get_logger
from src.utils.operation_log import log_operation

logger = get_logger(__name__)

router = APIRouter(prefix="/grading", tags=["grading"])


async def _verify_exam_ownership(exam_set_id: str, teacher_id: str) -> None:
    """Verify the exam belongs to this teacher. Raises 404 if not found."""
    db = get_mongo_db()
    exam = await db["exams"].find_one(
        {"exam_id": exam_set_id, "teacher_id": teacher_id}, {"_id": 1},
    )
    if exam is None:
        raise HTTPException(status_code=404, detail="资源不存在")


class AdjustRequest(BaseModel):
    """PATCH /grading/answers/{id}/adjust request body."""

    adjustments: dict = Field(default_factory=dict, description="question_id -> {score, comment}")
    total_score: float | None = None


class BatchGradeRequest(BaseModel):
    """POST /grading/batch-grade request body."""

    exam_set_id: str


# ── GET /grading/answers ──────────────────────────────────────


@router.get("/answers", response_model=BaseResponse, summary="答卷列表")
async def list_answers(
    exam_set_id: str,
    status: str | None = None,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get student answers for an exam set."""
    teacher_id = current_user.teacher_id or ""
    await _verify_exam_ownership(exam_set_id, teacher_id)
    stmt = select(StudentAnswer).where(StudentAnswer.exam_set_id == exam_set_id)
    if status:
        stmt = stmt.where(StudentAnswer.status == status)
    result = await session.execute(stmt)
    answers = result.scalars().all()
    data = [
        {
            "answer_id": a.answer_id,
            "exam_set_id": a.exam_set_id,
            "student_id": a.student_id,
            "student_name": a.student_name,
            "total_score": a.total_score,
            "status": a.status,
            "graded_by": a.graded_by,
            "graded_at": a.graded_at.isoformat() if a.graded_at else None,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in answers
    ]
    return BaseResponse(data=data)


# ── GET /grading/answers/{answer_id} ─────────────────────────


@router.get("/answers/{answer_id}", response_model=BaseResponse, summary="答卷详情")
async def get_answer_detail(
    answer_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get detailed answer including grading results."""
    result = await session.execute(
        select(StudentAnswer).where(StudentAnswer.answer_id == answer_id)
    )
    answer = result.scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="资源不存在")

    teacher_id = current_user.teacher_id or ""
    await _verify_exam_ownership(answer.exam_set_id, teacher_id)

    data = {
        "answer_id": answer.answer_id,
        "exam_set_id": answer.exam_set_id,
        "student_id": answer.student_id,
        "student_name": answer.student_name,
        "answers": json.loads(answer.answers) if answer.answers else {},
        "total_score": answer.total_score,
        "grading_detail": json.loads(answer.grading_detail) if answer.grading_detail else None,
        "graded_by": answer.graded_by,
        "graded_at": answer.graded_at.isoformat() if answer.graded_at else None,
        "teacher_adjustments": json.loads(answer.teacher_adjustments) if answer.teacher_adjustments else None,
        "status": answer.status,
        "created_at": answer.created_at.isoformat() if answer.created_at else None,
    }
    return BaseResponse(data=data)


# ── POST /grading/answers/{answer_id}/grade ──────────────────


@router.post("/answers/{answer_id}/grade", response_model=BaseResponse, summary="单张AI批改")
async def grade_single_answer(
    answer_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Grade a single student answer using AI."""
    from src.agents.grading import grading_node
    from src.agents.tracing import build_trace_config

    teacher_id = current_user.teacher_id or ""

    result = await session.execute(
        select(StudentAnswer).where(StudentAnswer.answer_id == answer_id)
    )
    answer = result.scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="资源不存在")

    await _verify_exam_ownership(answer.exam_set_id, teacher_id)

    # Load exam questions
    db = get_mongo_db()
    exam = await db["exams"].find_one({"exam_id": answer.exam_set_id}, {"_id": 0})
    if not exam:
        raise HTTPException(status_code=404, detail="试卷不存在")

    questions = exam.get("questions", [])
    student_answers = json.loads(answer.answers) if answer.answers else {}

    # Retrieve RAG context from outline for grading reference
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
            logger.debug("Failed to load grading reference from outline %s", outline_id)

    # Build grading input
    grading_input = []
    for q in questions:
        q_id = q.get("question_id", "")
        grading_input.append({
            "question_id": q_id,
            "type": q.get("type", "choice"),
            "stem": q.get("stem", ""),
            "answer": q.get("answer", ""),
            "score": q.get("score", 10),
            "student_answer": student_answers.get(q_id, ""),
        })

    state = {
        "user_message": "单张批改",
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
        intent="grade_single",
        run_name="grading-single",
    )

    grading_result = await grading_node(state, config=trace_config)
    result_data = grading_result.get("grading_result")

    if result_data:
        # Update database
        db_result = await session.execute(
            select(StudentAnswer).where(StudentAnswer.answer_id == answer_id)
        )
        ans = db_result.scalar_one_or_none()
        if ans:
            ans.total_score = result_data.get("total_score", 0)
            ans.grading_detail = json.dumps(result_data, ensure_ascii=False)
            ans.graded_by = "ai"
            ans.graded_at = datetime.now(timezone.utc)
            ans.status = "graded"
            await session.commit()

        await log_operation(current_user.user_id, "AI批改", f"答卷 {answer_id}")
        return BaseResponse(data=result_data)

    return BaseResponse(code=500, message="批改失败")


# ── PATCH /grading/answers/{answer_id}/adjust ────────────────


@router.patch("/answers/{answer_id}/adjust", response_model=BaseResponse, summary="教师修改分数")
async def adjust_score(
    answer_id: str,
    data: AdjustRequest,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Teacher adjusts scores and comments for a graded answer."""
    result = await session.execute(
        select(StudentAnswer).where(StudentAnswer.answer_id == answer_id)
    )
    answer = result.scalar_one_or_none()
    if answer is None:
        raise HTTPException(status_code=404, detail="资源不存在")

    teacher_id = current_user.teacher_id or ""
    await _verify_exam_ownership(answer.exam_set_id, teacher_id)

    answer.teacher_adjustments = json.dumps(data.adjustments, ensure_ascii=False)
    if data.total_score is not None:
        answer.total_score = data.total_score
    answer.graded_by = "teacher"
    answer.graded_at = datetime.now(timezone.utc)
    answer.status = "adjusted"
    await session.commit()

    await log_operation(current_user.user_id, "教师修正分数", f"答卷 {answer_id}")
    return BaseResponse(message="分数已修改")


# ── POST /grading/batch-grade ────────────────────────────────


@router.post("/batch-grade", response_model=BaseResponse, summary="一键全批")
async def batch_grade(
    data: BatchGradeRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Start batch grading of all pending answers for an exam set."""
    teacher_id = current_user.teacher_id or ""
    await _verify_exam_ownership(data.exam_set_id, teacher_id)
    task_id = uuid.uuid4().hex[:16]

    # Start in background
    asyncio.create_task(
        grading_batch_service.start_batch_grading(task_id, data.exam_set_id, teacher_id)
    )

    await log_operation(current_user.user_id, "批量批改", f"试卷 {data.exam_set_id}")
    return BaseResponse(data={"task_id": task_id, "message": "批量批改已开始"})


# ── GET /grading/batch-grade/{task_id}/progress ──────────────


@router.get("/batch-grade/{task_id}/progress", response_model=BaseResponse, summary="批量进度")
async def batch_progress(
    task_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get batch grading progress."""
    progress = await grading_batch_service.get_batch_progress(task_id)
    return BaseResponse(data=progress)
