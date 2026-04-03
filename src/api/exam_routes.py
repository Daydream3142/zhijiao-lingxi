"""Exam API routes: generate questions, grade answers, and exam CRUD."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from src.agents.grading import grading_node
from src.agents.question import build_question_graph, question_node
from src.agents.tracing import build_trace_config
from src.api.dependencies import get_current_user
from src.db.mongodb import get_mongo_db
from src.models.grading import GradeRequest
from src.models.question import ExamGenerateRequest
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/exam", tags=["exam"])


# ── POST /exam/generate (template-based) ─────────────────────


@router.post("/generate", response_model=BaseResponse)
async def generate_questions(
    req: Optional[ExamGenerateRequest] = None,
    topic: str = "",
    chapter: str = "",
    question_count: int = 10,
    course_id: str = "",
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Generate a question set.

    Accepts either an ExamGenerateRequest body (with exam_template) or
    legacy query params (topic, chapter, question_count).
    """
    teacher_id = current_user.teacher_id or ""
    session_id = uuid.uuid4().hex[:16]

    if req and req.exam_template.total_count > 0:
        # Template-based generation via independent sub-graph
        # Use full teaching plan from request if available, else build minimal one
        if req.teaching_plan:
            plan = {
                "chapter": req.teaching_plan.get("chapter", req.chapter),
                "topic": req.teaching_plan.get("topic", req.topic),
                "knowledge_points": req.teaching_plan.get("knowledge_points", []),
                "objectives": req.teaching_plan.get("objectives", []),
            }
        elif req.topic or req.chapter:
            plan = {
                "chapter": req.chapter,
                "topic": req.topic,
                "knowledge_points": [],
                "objectives": [],
            }
        else:
            plan = None

        state: dict = {
            "user_message": req.topic or "生成一套测试题",
            "course_id": req.course_id or course_id,
            "session_id": session_id,
            "teaching_plan": plan,
            "exam_template": req.exam_template.model_dump(),
            "agent_outputs": [],
            "errors": [],
        }

        # Load outline context if outline_id provided
        if req.outline_id:
            try:
                from src.services.outline_service import get_outline_by_id
                outline = await get_outline_by_id(req.outline_id, teacher_id)
                if outline:
                    import json as _json
                    state["outline_id"] = req.outline_id
                    state["lecture_title"] = outline.get("title", "")
                    state["teacher_topics"] = outline.get("topics_text", "").split("\n") if outline.get("topics_text") else []
                    matched_ids = outline.get("matched_topic_ids", "")
                    if isinstance(matched_ids, str) and matched_ids:
                        state["matched_topic_ids"] = _json.loads(matched_ids)
                    elif isinstance(matched_ids, list):
                        state["matched_topic_ids"] = matched_ids
            except Exception:
                logger.debug("Failed to load outline for exam generation")

        trace_config = build_trace_config(
            teacher_id=teacher_id,
            session_id=session_id,
            intent="generate_exam",
            run_name="question-generate-template",
        )
        graph = build_question_graph().compile()
        result = await graph.ainvoke(state, config=trace_config)
    else:
        # Legacy query-param generation
        state = {
            "user_message": topic or "生成一套测试题",
            "teacher_id": teacher_id,
            "course_id": course_id,
            "session_id": session_id,
            "teaching_plan": {
                "chapter": chapter,
                "topic": topic,
                "knowledge_points": [],
                "objectives": [],
            } if (topic or chapter) else None,
            "agent_outputs": [
                {
                    "agent": "orchestrator",
                    "action": "identify_intent",
                    "intent": "generate_exam",
                    "params": {"question_count": question_count},
                }
            ],
            "errors": [],
        }

        trace_config = build_trace_config(
            teacher_id=teacher_id,
            session_id=session_id,
            intent="generate_exam",
            run_name="question-generate",
        )
        result = await question_node(state, config=trace_config)

    if result.get("question_set"):
        return BaseResponse(data={"question_set": result["question_set"]})

    error_msg = "出题失败"
    if result.get("errors"):
        error_msg = result["errors"][0].get("error", error_msg)
    return BaseResponse(code=500, message=error_msg)


# ── POST /exam/grade ─────────────────────────────────────────


@router.post("/grade", response_model=BaseResponse)
async def grade_answers(
    data: GradeRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Grade a batch of student answers."""
    grading_input = [item.model_dump() for item in data.items]

    state = {
        "user_message": "批改作业",
        "teacher_id": current_user.teacher_id or "",
        "course_id": "",
        "session_id": uuid.uuid4().hex[:16],
        "grading_input": grading_input,
        "agent_outputs": [],
        "errors": [],
    }

    trace_config = build_trace_config(
        teacher_id=current_user.teacher_id or "",
        session_id=state["session_id"],
        intent="grade_assignment",
        run_name="grading-grade",
    )
    result = await grading_node(state, config=trace_config)

    if result.get("grading_result"):
        grading_result = result["grading_result"]
        grading_result["question_set_id"] = data.question_set_id
        grading_result["student_id"] = data.student_id
        return BaseResponse(data=grading_result)

    error_msg = "批改失败"
    if result.get("errors"):
        error_msg = result["errors"][0].get("error", error_msg)
    return BaseResponse(code=500, message=error_msg)


# ── POST /exam/save (persist exam to MongoDB) ────────────────


@router.post("/save", response_model=BaseResponse)
async def save_exam(
    data: dict,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Save an exam/question set to MongoDB for persistence."""
    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()

    exam_id = data.get("question_set_id") or uuid.uuid4().hex[:16]
    doc = {
        "exam_id": exam_id,
        "teacher_id": teacher_id,
        "title": data.get("title", "未命名测试"),
        "course_id": data.get("course_id", ""),
        "chapter": data.get("chapter", ""),
        "outline_id": data.get("outline_id", ""),
        "lecture_title": data.get("lecture_title", ""),
        "questions": data.get("questions", []),
        "total_score": data.get("total_score", 0),
        "question_count": len(data.get("questions", [])),
        "exam_template": data.get("exam_template"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    await db["exams"].update_one(
        {"exam_id": exam_id, "teacher_id": teacher_id},
        {"$set": doc},
        upsert=True,
    )

    return BaseResponse(data={"exam_id": exam_id, "message": "试卷已保存"})


# ── GET /exam/sets (list exams) ──────────────────────────────


@router.get("/sets", response_model=BaseResponse, summary="获取试卷列表")
async def list_exams(
    limit: int = 20,
    course_id: str = "",
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """List saved exams from MongoDB."""
    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()

    query: dict = {"teacher_id": teacher_id}
    if course_id:
        query["course_id"] = course_id

    cursor = db["exams"].find(
        query,
        {"_id": 0},
    ).sort("created_at", -1).limit(limit)
    exams = await cursor.to_list(length=limit)
    return BaseResponse(data=exams)


# ── GET /exam/sets/{id} (exam detail) ────────────────────────


@router.get("/sets/{exam_id}", response_model=BaseResponse, summary="获取试卷详情")
async def get_exam(
    exam_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get a specific exam by ID."""
    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()
    exam = await db["exams"].find_one(
        {"exam_id": exam_id, "teacher_id": teacher_id}, {"_id": 0},
    )
    if exam is None:
        raise HTTPException(status_code=404, detail="资源不存在")
    return BaseResponse(data=exam)


# ── POST /exam/sets/{id}/publish ─────────────────────────────


@router.post("/sets/{exam_id}/publish", response_model=BaseResponse, summary="发布试卷")
async def publish_exam(
    exam_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Mark an exam set as published."""
    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()
    result = await db["exams"].update_one(
        {"exam_id": exam_id, "teacher_id": teacher_id},
        {"$set": {"status": "published", "published_at": datetime.now(timezone.utc).isoformat()}},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="试卷不存在")
    return BaseResponse(message="试卷已发布")


# ── PUT /exam/sets/{id}/questions ─────────────────────────────


@router.put("/sets/{exam_id}/questions", response_model=BaseResponse, summary="更新试卷题目")
async def update_exam_questions(
    exam_id: str,
    data: dict,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Update the questions array of an existing exam set.

    Sync strategy:
    - exams: overwrite questions array, recalculate total_score/question_count
    - question_bank: sync edited questions (update doc + ChromaDB embedding)
    - question_bank DELETE: NOT done here — bank entries may be referenced by other exams
    """
    teacher_id = current_user.teacher_id or ""
    questions = data.get("questions", [])
    db = get_mongo_db()

    # 1. Update exams collection
    total_score = sum(q.get("score", 0) for q in questions)
    result = await db["exams"].update_one(
        {"exam_id": exam_id, "teacher_id": teacher_id},
        {"$set": {
            "questions": questions,
            "total_score": total_score,
            "question_count": len(questions),
        }},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="试卷不存在或无权修改")

    # 2. Sync edited questions to question_bank
    for q in questions:
        qid = q.get("question_id")
        if not qid:
            continue
        try:
            await db["question_bank"].update_one(
                {"question_id": qid},
                {"$set": {
                    "question": q,
                    "quality_score": min(round(
                        q.get("quality_score", 0.5) + (0.2 if q.get("is_teacher_edited") else 0), 2
                    ), 1.0),
                }},
            )
        except Exception as e:
            logger.warning("Failed to sync question %s to bank: %s", qid, e)

    return BaseResponse(data={
        "exam_id": exam_id,
        "question_count": len(questions),
        "total_score": total_score,
    })


# ── DELETE /exam/sets/{id} ───────────────────────────────────


@router.delete("/sets/{exam_id}", response_model=BaseResponse, summary="删除试卷")
async def delete_exam(
    exam_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete an exam."""
    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()
    result = await db["exams"].delete_one(
        {"exam_id": exam_id, "teacher_id": teacher_id}
    )
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail=f"试卷 {exam_id} 不存在或无权删除")
    return BaseResponse(message="试卷已删除")
