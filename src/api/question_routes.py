"""Question pipeline API routes: outline, generate (SSE), draft CRUD, bank, confirm."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from src.agents.question import (
    estimate_generation_cost,
    generate_outline,
    generate_questions_pipeline,
    validate_questions_pipeline,
    _generate_batch,
    _truncate_chunks,
    _group_outline_for_batch,
)
from src.api.dependencies import get_current_user
from src.models.question import (
    ConfirmRequest,
    DifficultyDistribution,
    CognitiveDistribution,
    ExamPreset,
    GenerateRequest,
    OutlineRequest,
    Question,
    QuestionBankEntry,
    QuestionOutlineItem,
    RegenerateRequest,
)
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services.question_bank_service import (
    add_draft_question,
    batch_save_to_bank,
    delete_draft,
    delete_draft_question,
    delete_from_bank,
    get_bank_stats,
    get_draft,
    query_from_bank,
    save_draft,
    update_draft_question,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/questions", tags=["questions"])

# ── Sentinel for SSE generation completion ───────────────────────

_GENERATION_COMPLETE = object()

# ── Preset templates (hardcoded) ─────────────────────────────────

PRESET_TEMPLATES: list[ExamPreset] = [
    ExamPreset(
        template_id="TPL_QUIZ",
        name="随堂测验",
        description="课堂即时检测，快速了解学生掌握情况",
        question_types={"choice": 5, "fill": 3, "true_false": 2},
        difficulty=DifficultyDistribution(easy=0.4, medium=0.4, hard=0.2),
        cognitive=CognitiveDistribution(remember=0.3, understand=0.4, apply=0.2, analyze=0.1),
        total_score=50,
        time_limit_minutes=15,
    ),
    ExamPreset(
        template_id="TPL_HOMEWORK",
        name="章节作业",
        description="章节学习后的综合练习，涵盖多种题型",
        question_types={"choice": 8, "fill": 5, "true_false": 5, "short_answer": 2},
        difficulty=DifficultyDistribution(easy=0.3, medium=0.5, hard=0.2),
        cognitive=CognitiveDistribution(remember=0.2, understand=0.3, apply=0.3, analyze=0.15, evaluate=0.05),
        total_score=100,
        time_limit_minutes=45,
    ),
    ExamPreset(
        template_id="TPL_MIDTERM",
        name="期中考试",
        description="期中综合测评，覆盖前半学期核心知识点",
        question_types={"choice": 15, "fill": 10, "true_false": 10, "short_answer": 3},
        difficulty=DifficultyDistribution(easy=0.2, medium=0.5, hard=0.3),
        cognitive=CognitiveDistribution(remember=0.15, understand=0.25, apply=0.30, analyze=0.20, evaluate=0.10),
        total_score=100,
        time_limit_minutes=90,
    ),
    ExamPreset(
        template_id="TPL_FINAL",
        name="期末考试",
        description="学期末综合考试，全面评估学生学习成果",
        question_types={"choice": 20, "fill": 10, "true_false": 10, "short_answer": 3, "essay": 2},
        difficulty=DifficultyDistribution(easy=0.2, medium=0.45, hard=0.35),
        cognitive=CognitiveDistribution(remember=0.10, understand=0.20, apply=0.30, analyze=0.25, evaluate=0.10, create=0.05),
        total_score=100,
        time_limit_minutes=120,
    ),
]

_TEMPLATE_MAP = {t.template_id: t for t in PRESET_TEMPLATES}


# ── SSE helper ───────────────────────────────────────────────────


def _sse_event(event: str, data: Any) -> str:
    """Format a single SSE event."""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


# ── GET /questions/templates ─────────────────────────────────────


@router.get("/templates", response_model=BaseResponse, summary="获取预设出题模板")
async def list_templates() -> BaseResponse:
    """Return the 4 preset exam templates."""
    return BaseResponse(data=[t.model_dump() for t in PRESET_TEMPLATES])


# ── POST /questions/outline ──────────────────────────────────────


@router.post("/outline", response_model=BaseResponse, summary="生成出题大纲")
async def create_outline(
    req: OutlineRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Stage 1: Generate question outline from knowledge points and template."""
    # Resolve template
    if req.template_id and req.template_id in _TEMPLATE_MAP:
        template = _TEMPLATE_MAP[req.template_id].model_copy()
    else:
        template = ExamPreset(
            template_id="custom",
            name="自定义",
            question_types=req.question_types or {"choice": 5, "fill": 3, "true_false": 2},
            total_score=100,
        )

    # Override template fields if provided
    if req.question_types:
        template.question_types = req.question_types
    if req.difficulty:
        template.difficulty = req.difficulty
    if req.cognitive:
        template.cognitive = req.cognitive
    template.knowledge_coverage = req.knowledge_coverage

    outline = await generate_outline(
        knowledge_points=req.knowledge_points,
        template=template,
        weak_points=req.weak_points or None,
        lecture_title=req.lecture_title,
    )

    # Estimate cost
    cost_estimate = estimate_generation_cost(outline)

    # Check bank availability
    bank_available = 0
    if req.use_bank:
        try:
            from src.services.question_bank_service import retrieve_from_bank_for_exam
            bank_items = await retrieve_from_bank_for_exam(
                req.course_id,
                [item.model_dump() for item in outline],
            )
            bank_available = len(bank_items)
        except Exception:
            pass

    need_generate = len(outline) - bank_available

    return BaseResponse(data={
        "outline": [item.model_dump() for item in outline],
        "bank_available": bank_available,
        "need_generate": max(0, need_generate),
        "cost_estimate": cost_estimate,
        "template": template.model_dump(),
    })


# ── POST /questions/generate (SSE) ──────────────────────────────


@router.post("/generate", summary="批量生成题目（SSE 流式）")
async def generate_questions_stream(
    req: GenerateRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> StreamingResponse:
    """Stage 2+3: Generate questions with SSE streaming by batch."""
    teacher_id = current_user.teacher_id or ""
    outline = req.outline

    if not outline:
        async def _error_stream() -> AsyncIterator[str]:
            yield _sse_event("error", {"message": "出题大纲为空"})
        return StreamingResponse(_error_stream(), media_type="text/event-stream")

    queue: asyncio.Queue[Any] = asyncio.Queue()

    async def run_generation() -> None:
        """Background task: generate + validate + save draft."""
        try:
            # Bank retrieval phase
            await queue.put(("progress", {"stage": "bank_retrieve", "message": "正在检索题库..."}))

            bank_questions: list[Question] = []
            if req.use_bank:
                try:
                    from src.services.question_bank_service import retrieve_from_bank_for_exam
                    bank_items = await retrieve_from_bank_for_exam(
                        req.course_id,
                        [item.model_dump() for item in outline],
                    )
                    for item in bank_items:
                        try:
                            q_data = item.get("question", {})
                            q = Question(**q_data)
                            q.origin = "bank_reused"
                            bank_questions.append(q)
                        except Exception:
                            pass
                except Exception:
                    logger.debug("Bank retrieval failed, generating all from scratch")

            # Determine which outline items still need generation
            need_generate = outline  # For now, generate all (bank matching is best-effort)

            total_batches = len(_group_outline_for_batch(need_generate))
            completed_batches = 0

            async def on_batch_ready(
                batch_qs: list[Question],
                completed: int,
                total: int,
            ) -> None:
                nonlocal completed_batches
                completed_batches = completed
                for q in batch_qs:
                    await queue.put(("question_ready", q.model_dump(mode="json")))
                await queue.put(("progress", {
                    "stage": "generating",
                    "message": f"正在生成题目... ({completed}/{total})",
                    "completed": completed,
                    "total": total,
                }))

            # Generation phase
            await queue.put(("progress", {
                "stage": "generating",
                "message": f"开始生成题目... (0/{total_batches})",
                "completed": 0,
                "total": total_batches,
            }))

            generated, failed = await generate_questions_pipeline(
                need_generate,
                course_id=req.course_id,
                on_batch_ready=on_batch_ready,
            )

            # Validation phase
            await queue.put(("progress", {"stage": "validating", "message": "正在校验题目质量..."}))
            all_questions = bank_questions + generated
            validated = await validate_questions_pipeline(all_questions, req.course_id)

            # Save draft to Redis
            draft_id = ""
            try:
                draft_id = await save_draft(
                    teacher_id,
                    [q.model_dump(mode="json") for q in validated],
                    req.course_id,
                    [item.model_dump(mode="json") for item in outline],
                )
            except Exception:
                logger.warning("Failed to save draft to Redis", exc_info=True)

            # Build validation summary
            valid_count = sum(1 for q in validated if q.validation_result and q.validation_result.is_valid)
            invalid_count = len(validated) - valid_count

            await queue.put(("complete", {
                "questions": [q.model_dump(mode="json") for q in validated],
                "draft_id": draft_id,
                "total": len(validated),
                "valid": valid_count,
                "invalid": invalid_count,
                "failed_items": len(failed),
                "bank_reused": len(bank_questions),
                "validation_summary": {
                    "total": len(validated),
                    "valid": valid_count,
                    "invalid": invalid_count,
                },
            }))

        except Exception as exc:
            logger.exception("Generation pipeline failed")
            await queue.put(("error", str(exc)))
        finally:
            await queue.put(_GENERATION_COMPLETE)

    # Launch generation in background task
    asyncio.create_task(run_generation())

    async def _event_stream() -> AsyncIterator[str]:
        """SSE generator: read from queue until sentinel."""
        while True:
            item = await queue.get()
            if item is _GENERATION_COMPLETE:
                break
            if isinstance(item, tuple) and len(item) == 2:
                event_type, data = item
                yield _sse_event(event_type, data)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── GET /questions/draft/{draft_id} ─────────────────────────────


@router.get("/draft/{draft_id}", response_model=BaseResponse, summary="获取题目草稿")
async def get_question_draft(
    draft_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Retrieve a question draft from Redis."""
    teacher_id = current_user.teacher_id or ""
    data = await get_draft(teacher_id, draft_id)
    if data is None:
        raise HTTPException(status_code=404, detail="草稿不存在或已过期")
    return BaseResponse(data=data)


# ── PUT /questions/{question_id} ─────────────────────────────────


class QuestionUpdateBody(BaseModel):
    """Body for PUT /questions/{question_id}."""

    draft_id: str
    stem: Optional[str] = None
    options: Optional[list[str]] = None
    answer: Optional[str] = None
    explanation: Optional[str] = None
    difficulty: Optional[str] = None
    score: Optional[int] = None


@router.put("/{question_id}", response_model=BaseResponse, summary="编辑草稿中的题目")
async def update_question(
    question_id: str,
    body: QuestionUpdateBody,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Update a specific question within a draft."""
    teacher_id = current_user.teacher_id or ""
    updated_fields = body.model_dump(exclude={"draft_id"}, exclude_none=True)

    success = await update_draft_question(
        teacher_id, body.draft_id, question_id, updated_fields,
    )
    if not success:
        raise HTTPException(status_code=404, detail="草稿或题目不存在")
    return BaseResponse(message="题目已更新")


# ── POST /questions/{question_id}/regenerate ─────────────────────


@router.post("/{question_id}/regenerate", response_model=BaseResponse, summary="重新生成单题")
async def regenerate_question(
    question_id: str,
    body: RegenerateRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Regenerate a single question: remove old from draft, generate new, add to draft."""
    teacher_id = current_user.teacher_id or ""

    # Delete old question from draft
    await delete_draft_question(teacher_id, body.draft_id, question_id)

    # Generate new question
    from src.agents.question import _generate_batch
    from src.agents.tools.question_tools import retrieve_knowledge_chunks

    chunks = await retrieve_knowledge_chunks(
        body.outline_item.knowledge_point_name,
        body.outline_item.description_hint,
        n_results=5,
    )
    truncated = _truncate_chunks(chunks)
    kp_chunks = {body.outline_item.knowledge_point_id: truncated}

    sem = asyncio.Semaphore(1)
    new_questions = await _generate_batch([body.outline_item], kp_chunks, sem)

    if not new_questions:
        raise HTTPException(status_code=500, detail="重新生成失败，请重试")

    new_q = new_questions[0]
    success = await add_draft_question(
        teacher_id, body.draft_id, new_q.model_dump(mode="json"),
    )
    if not success:
        raise HTTPException(status_code=404, detail="草稿不存在或已过期")

    return BaseResponse(data={"question": new_q.model_dump(mode="json")})


# ── DELETE /questions/{question_id} ──────────────────────────────


@router.delete("/{question_id}", response_model=BaseResponse, summary="从草稿中删除题目")
async def delete_question_from_draft(
    question_id: str,
    draft_id: str = Query(..., description="草稿 ID"),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Remove a question from a draft."""
    teacher_id = current_user.teacher_id or ""
    success = await delete_draft_question(teacher_id, draft_id, question_id)
    if not success:
        raise HTTPException(status_code=404, detail="草稿或题目不存在")
    return BaseResponse(message="题目已删除")


# ── POST /questions/confirm ──────────────────────────────────────


@router.post("/confirm", response_model=BaseResponse, summary="确认入库")
async def confirm_questions(
    req: ConfirmRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Confirm questions from draft: save to bank and delete draft."""
    teacher_id = current_user.teacher_id or ""
    data = await get_draft(teacher_id, req.draft_id)
    if data is None:
        raise HTTPException(status_code=404, detail="草稿不存在或已过期")

    questions_data = data.get("questions", [])
    if not questions_data:
        raise HTTPException(status_code=400, detail="草稿中没有题目")

    entries: list[QuestionBankEntry] = []
    for qd in questions_data:
        try:
            q = Question(**qd)
            # Compute quality score based on validation
            quality = 0.5  # default
            if q.validation_result:
                if q.validation_result.is_valid:
                    quality = 0.7 + q.validation_result.grounding_score * 0.3
                else:
                    quality = 0.3

            entries.append(QuestionBankEntry(
                question_id=q.question_id,
                course_id=req.course_id or data.get("course_id", ""),
                question=q,
                tags=[q.knowledge_point_name] if q.knowledge_point_name else [],
                quality_score=round(quality, 4),
                created_by=teacher_id,
            ))
        except Exception:
            logger.warning("Skipping invalid question during confirm: %s", qd.get("question_id", "?"))

    saved = await batch_save_to_bank(entries)

    # Also create an exam set entry so it shows up in the exam list
    exam_id = uuid.uuid4().hex[:16]
    total_score = sum(qd.get("score", 0) for qd in questions_data)
    try:
        from src.db.mongodb import get_mongo_db
        db = get_mongo_db()
        await db["exams"].insert_one({
            "exam_id": exam_id,
            "teacher_id": teacher_id,
            "title": req.title or f"测试 - {datetime.now().strftime('%m/%d %H:%M')}",
            "course_id": req.course_id or data.get("course_id", ""),
            "lecture_title": data.get("lecture_title", ""),
            "questions": questions_data,
            "total_score": total_score,
            "question_count": len(questions_data),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.warning("Failed to create exam set after confirm", exc_info=True)

    # Delete draft after successful save
    try:
        await delete_draft(teacher_id, req.draft_id)
    except Exception:
        logger.warning("Failed to delete draft after confirm (TTL will expire)")

    return BaseResponse(data={
        "saved": saved,
        "total": len(entries),
        "exam_id": exam_id,
        "message": f"已入库 {saved} 道题目",
    })


# ── GET /questions/bank ──────────────────────────────────────────


@router.get("/bank", response_model=BaseResponse, summary="查询题库")
async def list_bank_questions(
    course_id: str = Query("", description="课程 ID"),
    question_type: Optional[str] = Query(None, description="题型"),
    kp_id: Optional[str] = Query(None, description="知识点 ID"),
    difficulty: Optional[str] = Query(None, description="难度"),
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(20, ge=1, le=100, description="每页数量"),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Query questions from the bank with pagination."""
    items, total = await query_from_bank(
        course_id, question_type, kp_id, difficulty, page, size,
    )
    return BaseResponse(data={
        "items": items,
        "total": total,
        "page": page,
        "size": size,
    })


# ── DELETE /questions/bank/{question_id} ─────────────────────────


@router.delete("/bank/{question_id}", response_model=BaseResponse, summary="从题库删除题目")
async def delete_bank_question(
    question_id: str,
    course_id: str = Query("", description="课程 ID"),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete a question from the bank (MongoDB + ChromaDB)."""
    deleted = await delete_from_bank(question_id, course_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="题目不存在")
    return BaseResponse(message="题目已删除")


# ── GET /questions/bank/stats ────────────────────────────────────


@router.get("/bank/stats", response_model=BaseResponse, summary="题库统计")
async def bank_statistics(
    course_id: str = Query("", description="课程 ID"),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get aggregated statistics for the question bank."""
    stats = await get_bank_stats(course_id)
    return BaseResponse(data=stats)
