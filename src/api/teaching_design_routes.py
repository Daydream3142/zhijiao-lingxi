"""Teaching Design API routes: per-page endpoints for lesson plan management."""

from __future__ import annotations

import json
import uuid
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agents.teaching_design import build_teaching_design_graph
from src.agents.tools.db_tools import load_plan_draft
from src.agents.tracing import build_trace_config
from src.api.dependencies import get_current_user
from src.models.response import BaseResponse
from src.models.teaching_plan import RefineRequest
from src.models.user import UserInfo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/teaching-design", tags=["teaching-design"])


class TeachingDesignChatRequest(BaseModel):
    """POST /teaching-design/chat request body."""

    message: str
    session_id: Optional[str] = None
    course_id: str = Field(default="CRS001", description="课程 ID")
    outline_id: Optional[str] = Field(default=None, description="大纲讲次 ID")
    lecture_title: Optional[str] = Field(default=None, description="讲次标题")
    teacher_topics: Optional[list[str]] = Field(default=None, description="教师自定义教学内容")
    matched_topic_ids: Optional[list[str]] = Field(default=None, description="匹配的知识点 ID 列表")
    lecture_description: Optional[str] = Field(default=None, description="讲次描述")
    class_hours: Optional[int] = Field(default=None, description="计划课时")


def _sse_event(event: str, data: Any) -> str:
    """Format a single SSE event."""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


# ── POST /teaching-design/chat (SSE stream) ──────────────────


@router.post("/chat")
async def teaching_design_chat(
    req: TeachingDesignChatRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> StreamingResponse:
    """Generate or refine a teaching plan via SSE streaming.

    Uses the independent teaching design sub-graph.
    """
    session_id = req.session_id or uuid.uuid4().hex
    teacher_id = current_user.teacher_id or "" if current_user else ""

    initial_state: dict[str, Any] = {
        "user_message": req.message,
        "session_id": session_id,
        "course_id": req.course_id,
        "teacher_id": teacher_id,
        "messages": [],
        "agent_outputs": [],
        "errors": [],
    }
    if req.outline_id:
        initial_state["outline_id"] = req.outline_id
    if req.lecture_title:
        initial_state["lecture_title"] = req.lecture_title
    if req.teacher_topics:
        initial_state["teacher_topics"] = req.teacher_topics
    if req.matched_topic_ids:
        initial_state["matched_topic_ids"] = req.matched_topic_ids
    if req.lecture_description:
        initial_state["lecture_description"] = req.lecture_description
    if req.class_hours:
        initial_state["class_hours"] = req.class_hours

    async def _event_stream() -> AsyncIterator[str]:
        """Stream teaching design sub-graph events as SSE."""
        graph = build_teaching_design_graph().compile()
        trace_config = build_trace_config(
            teacher_id=teacher_id,
            session_id=session_id,
            intent="lesson_plan",
            run_name="teaching-design-chat",
        )

        try:
            yield _sse_event("agent_start", {"agent": "teaching_design", "status": "running"})

            result = await graph.ainvoke(initial_state, config=trace_config)

            teaching_plan = result.get("teaching_plan")
            if teaching_plan:
                yield _sse_event("agent_output", {
                    "agent": "teaching_design",
                    "status": "success",
                    "output": teaching_plan,
                })
            else:
                errors = result.get("errors", [])
                yield _sse_event("agent_output", {
                    "agent": "teaching_design",
                    "status": "error",
                    "output": errors[0].get("error", "生成失败") if errors else "生成失败",
                })

            yield _sse_event("final", {
                "session_id": session_id,
                "teaching_plan": teaching_plan,
                "agent_outputs": result.get("agent_outputs", []),
            })

        except Exception as exc:
            logger.exception("Teaching design stream error")
            yield _sse_event("error", {"message": str(exc)})

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── PATCH /teaching-design/{plan_id} (refine) ────────────────


@router.patch("/{plan_id}", response_model=BaseResponse)
async def refine_plan(
    plan_id: str,
    req: RefineRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Refine an existing lesson plan."""
    teacher_id = current_user.teacher_id or "" if current_user else ""

    existing_plan = await load_plan_draft(plan_id)
    if existing_plan is None:
        raise HTTPException(status_code=404, detail=f"教案草稿 {plan_id} 不存在或已过期")

    from src.agents.teaching_design import teaching_design_node

    refine_state: dict[str, Any] = {
        "user_message": req.instruction,
        "session_id": req.session_id,
        "course_id": "",
        "teacher_id": teacher_id,
        "teaching_plan": existing_plan,
        "teacher_profile": None,
        "memory_context": "",
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
        "reference_plans": req.reference_plans,
    }
    # Carry forward outline context from existing plan
    if isinstance(existing_plan, dict):
        if existing_plan.get("outline_id"):
            refine_state["outline_id"] = existing_plan["outline_id"]
        if existing_plan.get("lecture_title"):
            refine_state["lecture_title"] = existing_plan["lecture_title"]

    trace_config = build_trace_config(
        teacher_id=teacher_id,
        session_id=req.session_id,
        intent="lesson_plan_refine",
        run_name="teaching-design-refine",
    )
    result = await teaching_design_node(refine_state, config=trace_config)

    if result.get("errors"):
        return BaseResponse(code=500, message="教案修改失败", data={"errors": result["errors"]})

    updated_plan = result.get("teaching_plan", existing_plan)

    # Collect refine instruction for dynamic profile update
    if teacher_id and req.instruction:
        try:
            from src.db.redis_client import get_redis

            r = get_redis()
            refine_key = f"refine_cmds:{teacher_id}:{plan_id}"
            await r.rpush(refine_key, req.instruction)
            await r.expire(refine_key, 86400)  # 24h TTL
        except Exception:
            logger.warning("Failed to collect refine command to Redis", exc_info=True)

    return BaseResponse(data={
        "plan_id": updated_plan.get("plan_id", plan_id),
        "updated_plan": updated_plan,
        "version": updated_plan.get("version", 1),
    })


# ── GET /teaching-design/plans ────────────────────────────────


@router.get("/plans", response_model=BaseResponse, summary="获取教案历史列表")
async def list_plans(
    limit: int = 20,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """List saved teaching plans from MySQL."""
    from sqlalchemy import select

    from src.db.mysql import LessonPlan, async_session_factory

    teacher_id = current_user.teacher_id or "" if current_user else ""
    async with async_session_factory() as session:
        result = await session.execute(
            select(LessonPlan)
            .where(
                LessonPlan.teacher_id == teacher_id,
                LessonPlan.status == "published",
            )
            .order_by(LessonPlan.created_at.desc())
            .limit(limit)
        )
        rows = result.scalars().all()

    plans = []
    for row in rows:
        content: dict = {}
        try:
            content = json.loads(row.content) if row.content else {}
        except (json.JSONDecodeError, TypeError):
            pass
        plans.append({
            "plan_id": row.plan_id,
            "title": content.get("title", "未命名教案"),
            "chapter": content.get("chapter", ""),
            "lecture_title": row.lecture_title or content.get("lecture_title", ""),
            "outline_id": row.outline_id or content.get("outline_id", ""),
            "status": row.status,
            "created_at": row.created_at.isoformat() if row.created_at else "",
        })

    return BaseResponse(data=plans)


# ── GET /teaching-design/plans/{id} ───────────────────────────


@router.get("/plans/{plan_id}", response_model=BaseResponse, summary="获取教案详情")
async def get_plan(
    plan_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Get a specific teaching plan by ID from MySQL."""
    from sqlalchemy import select

    from src.db.mysql import LessonPlan, async_session_factory

    teacher_id = current_user.teacher_id or "" if current_user else ""
    async with async_session_factory() as session:
        result = await session.execute(
            select(LessonPlan).where(
                LessonPlan.plan_id == plan_id,
                LessonPlan.teacher_id == teacher_id,
            )
        )
        row = result.scalar_one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="教案不存在")

    content: dict = {}
    try:
        content = json.loads(row.content) if row.content else {}
    except (json.JSONDecodeError, TypeError):
        pass

    return BaseResponse(data={
        "plan_id": row.plan_id,
        "title": content.get("title", "未命名教案"),
        "content": content,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    })


# ── DELETE /teaching-design/plans/{id} ────────────────────────


@router.delete("/plans/{plan_id}", response_model=BaseResponse, summary="删除教案")
async def delete_plan(
    plan_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Delete a teaching plan from MySQL."""
    from sqlalchemy import select

    from src.db.mysql import LessonPlan, async_session_factory

    teacher_id = current_user.teacher_id or "" if current_user else ""
    async with async_session_factory() as session:
        async with session.begin():
            result = await session.execute(
                select(LessonPlan).where(
                    LessonPlan.plan_id == plan_id,
                    LessonPlan.teacher_id == teacher_id,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                raise HTTPException(status_code=404, detail=f"教案 {plan_id} 不存在或无权删除")
            await session.delete(row)
    return BaseResponse(message="教案已删除")


# ── POST /teaching-design/drafts/auto-save ──────────────────


class AutoSaveRequest(BaseModel):
    """POST /teaching-design/drafts/auto-save request body."""

    session_id: str = ""
    course_id: str = ""
    chapter: str = ""
    content: dict


@router.post("/drafts/auto-save", response_model=BaseResponse, summary="自动保存草稿")
async def auto_save_draft(
    req: AutoSaveRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Auto-save a plan draft to Redis, keyed by session_id."""
    from src.db.redis_client import redis_set_json

    teacher_id = current_user.teacher_id or "" if current_user else ""
    if req.session_id:
        key = f"draft:plan:{teacher_id}:{req.session_id}"
    else:
        key = f"draft:plan:{teacher_id}:{req.course_id}:{req.chapter}"
    await redis_set_json(key, req.content, ttl=604800)  # 7 days
    return BaseResponse(message="草稿已保存")


# ── GET /teaching-design/drafts/{session_id} ─────────────────


@router.get("/drafts/{session_id}", response_model=BaseResponse, summary="恢复草稿（按会话）")
async def get_draft_by_session(
    session_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Retrieve a saved draft from Redis by session_id."""
    from src.db.redis_client import redis_get_json

    teacher_id = current_user.teacher_id or "" if current_user else ""
    key = f"draft:plan:{teacher_id}:{session_id}"
    draft = await redis_get_json(key)
    if draft is None:
        return BaseResponse(code=404, message="无草稿", data=None)
    return BaseResponse(data=draft)


# ── GET /teaching-design/drafts/{course_id}/{chapter} (legacy) ──


@router.get("/drafts/{course_id}/{chapter}", response_model=BaseResponse, summary="恢复草稿（按章节）")
async def get_draft(
    course_id: str,
    chapter: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Retrieve a saved draft from Redis by course_id + chapter (legacy)."""
    from src.db.redis_client import redis_get_json

    teacher_id = current_user.teacher_id or "" if current_user else ""
    key = f"draft:plan:{teacher_id}:{course_id}:{chapter}"
    draft = await redis_get_json(key)
    if draft is None:
        return BaseResponse(code=404, message="无草稿", data=None)
    return BaseResponse(data=draft)


# ── PUT /teaching-design/plans/{plan_id} (replace content) ────


class UpdatePlanRequest(BaseModel):
    """PUT /teaching-design/plans/{plan_id} request body."""

    content: dict


@router.put("/plans/{plan_id}", response_model=BaseResponse, summary="替换教案内容")
async def update_plan_content(
    plan_id: str,
    req: UpdatePlanRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Replace the content of an existing teaching plan in MySQL."""
    from sqlalchemy import select

    from src.db.mysql import LessonPlan, async_session_factory
    from src.db.redis_client import redis_set_json

    teacher_id = current_user.teacher_id or "" if current_user else ""
    async with async_session_factory() as session:
        async with session.begin():
            result = await session.execute(
                select(LessonPlan).where(
                    LessonPlan.plan_id == plan_id,
                    LessonPlan.teacher_id == teacher_id,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                raise HTTPException(status_code=404, detail="教案不存在或无权修改")
            row.content = json.dumps(req.content, ensure_ascii=False)
            row.version = req.content.get("version", (row.version or 1))

    # Also update Redis draft
    await redis_set_json(f"draft:{plan_id}", req.content, ttl=604800)

    return BaseResponse(data={
        "plan_id": plan_id,
        "version": req.content.get("version", 1),
    })


# ── PATCH /teaching-design/plans/{plan_id}/publish ───────────


@router.patch("/plans/{plan_id}/publish", response_model=BaseResponse, summary="确认定稿")
async def publish_plan(
    plan_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Publish a teaching plan (change status to published)."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from src.db.mysql import LessonPlan, async_session_factory

    teacher_id = current_user.teacher_id or "" if current_user else ""

    async with async_session_factory() as session:
        async with session.begin():
            result = await session.execute(
                select(LessonPlan).where(
                    LessonPlan.plan_id == plan_id,
                    LessonPlan.teacher_id == teacher_id,
                )
            )
            plan = result.scalar_one_or_none()
            if plan is None:
                raise HTTPException(status_code=404, detail="教案不存在")
            plan.status = "published"
            plan.published_at = datetime.now(timezone.utc)

    # Read refine commands and trigger background profile update
    try:
        import asyncio

        from src.db.redis_client import get_redis

        refine_key = f"refine_cmds:{teacher_id}:{plan_id}"
        r = get_redis()
        refine_cmds = await r.lrange(refine_key, 0, -1)
        await r.delete(refine_key)

        if len(refine_cmds) >= 2:
            from src.services.teacher_profile_service import background_update_profile

            asyncio.create_task(background_update_profile(teacher_id, refine_cmds))
    except Exception:
        logger.warning("Failed to process refine commands on publish", exc_info=True)

    return BaseResponse(message="教案已定稿发布")


# ── POST /teaching-design/plans/{plan_id}/resources ──────────


# ── Session management endpoints ─────────────────────────────


class CreateSessionRequest(BaseModel):
    """POST /teaching-design/sessions request body."""

    course_id: str
    title: str = "新对话"
    scope: str = ""


class SaveMessagesRequest(BaseModel):
    """POST /teaching-design/sessions/{session_id}/messages request body."""

    course_id: str
    messages: list[dict]


@router.get("/sessions", response_model=BaseResponse, summary="获取会话列表")
async def list_sessions(
    course_id: str,
    scope: str = "",
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """List chat sessions for a teacher+course pair."""
    from src.services import memory_service

    teacher_id = current_user.teacher_id or "" if current_user else ""
    sessions = await memory_service.list_chat_sessions(teacher_id, course_id, scope=scope)
    return BaseResponse(data=sessions)


@router.post("/sessions", response_model=BaseResponse, summary="创建新会话")
async def create_session(
    req: CreateSessionRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Create a new chat session."""
    from src.services import memory_service

    teacher_id = current_user.teacher_id or "" if current_user else ""
    session_id = uuid.uuid4().hex
    session_info = await memory_service.create_chat_session(
        teacher_id, req.course_id, session_id, req.title, scope=req.scope,
    )
    return BaseResponse(data=session_info)


@router.delete("/sessions/{session_id}", response_model=BaseResponse, summary="删除会话")
async def delete_session(
    session_id: str,
    course_id: str,
    scope: str = "",
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Delete a chat session and its messages."""
    from src.services import memory_service

    teacher_id = current_user.teacher_id or "" if current_user else ""
    await memory_service.delete_chat_session(teacher_id, course_id, session_id, scope=scope)
    return BaseResponse(message="会话已删除")


@router.get("/sessions/{session_id}/messages", response_model=BaseResponse, summary="获取会话消息")
async def get_session_messages(
    session_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Get messages for a chat session."""
    from src.services import memory_service

    teacher_id = current_user.teacher_id or "" if current_user else ""
    messages = await memory_service.load_dialogue_messages(teacher_id, session_id)
    return BaseResponse(data=messages)


@router.post("/sessions/{session_id}/messages", response_model=BaseResponse, summary="保存会话消息")
async def save_session_messages(
    session_id: str,
    req: SaveMessagesRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Save messages for a chat session."""
    from src.services import memory_service

    teacher_id = current_user.teacher_id or "" if current_user else ""
    await memory_service.save_dialogue_messages(teacher_id, session_id, req.messages)
    return BaseResponse(message="消息已保存")


# ── Plan resource association ────────────────────────────────


class PlanResourceRequest(BaseModel):
    """POST /teaching-design/plans/{plan_id}/resources request body."""

    resource_ids: list[str]


@router.post("/plans/{plan_id}/resources", response_model=BaseResponse, summary="关联资源")
async def add_plan_resources(
    plan_id: str,
    req: PlanResourceRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Associate resources with a teaching plan."""
    from src.db.mysql import PlanResource, async_session_factory

    async with async_session_factory() as session:
        async with session.begin():
            for rid in req.resource_ids:
                session.add(PlanResource(plan_id=plan_id, resource_id=rid))
    return BaseResponse(data={"plan_id": plan_id, "added": len(req.resource_ids)})
