"""Agent orchestration API routes."""

from __future__ import annotations

import json
import uuid
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from src.agents.orchestrator import build_orchestrator_graph, orchestrator_workflow
from src.agents.teaching_design import teaching_design_node
from src.agents.tools.db_tools import load_plan_draft
from src.agents.tracing import build_trace_config
from src.api.dependencies import get_current_user
from src.db.mongodb import get_mongo_db
from src.db.redis_client import get_redis, redis_get_json
from src.models.response import BaseResponse
from src.models.teaching_plan import RefineRequest
from src.models.user import UserInfo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/agent", tags=["agent"])

# Task agent node names used in the SSE stream
_TASK_NODES = frozenset({
    "teaching_design", "resource", "resource_question_parallel",
    "question", "grading", "analytics", "chat",
})


_ALLOWED_CONTEXT_FIELDS = {
    "teaching_plan", "session_last_plan", "reference_plans",
    "outline_id", "lecture_title", "teacher_topics", "matched_topic_ids",
    "lecture_description", "class_hours", "reference_content",
    "prior_plan_id", "prior_version",
    "grading_input", "grading_reference",
    "requested_resource_type",
    "plan_variants", "selected_variant",
    "exam_template",
    "class_id",
}


class ChatRequest(BaseModel):
    """POST /api/v1/agent/chat request body."""

    message: str
    session_id: Optional[str] = None
    course_id: str = "CRS001"
    class_id: Optional[str] = None
    context: Optional[dict] = None


# ── SSE helpers ──────────────────────────────────────────────


def _sse_event(event: str, data: Any) -> str:
    """Format a single SSE event."""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


# ── POST /agent/chat (SSE streaming) ────────────────────────


@router.post("/chat")
async def agent_chat_stream(
    req: ChatRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> StreamingResponse:
    """Trigger the Orchestrator workflow and stream progress as SSE events.

    SSE event types:
    - intent: intent classification result
    - agent_start: an agent node has started
    - agent_output: an agent node has completed with output
    - final: aggregated final response
    - error: error information
    """
    session_id = req.session_id or uuid.uuid4().hex
    teacher_id = current_user.teacher_id or "" if current_user else ""

    initial_state: dict[str, Any] = {
        "user_message": req.message,
        "session_id": session_id,
        "course_id": req.course_id,
        "class_id": req.class_id or "",
        "teacher_id": teacher_id,
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }
    # Merge caller-provided context (e.g. teaching_plan for resource agent)
    if req.context:
        filtered = {k: v for k, v in req.context.items() if k in _ALLOWED_CONTEXT_FIELDS}
        if len(filtered) < len(req.context):
            dropped = set(req.context.keys()) - _ALLOWED_CONTEXT_FIELDS
            logger.warning("Dropped disallowed context fields: %s", dropped)
        initial_state.update(filtered)

    async def _event_stream() -> AsyncIterator[str]:
        """Stream LangGraph node events as SSE."""
        graph = build_orchestrator_graph().compile()
        final_state: dict = {}
        trace_config = build_trace_config(
            teacher_id=teacher_id,
            session_id=session_id,
            run_name="orchestrator-stream",
        )

        try:
            async for event in graph.astream(initial_state, config=trace_config, stream_mode="updates"):
                for node_name, node_output in event.items():
                    # Emit intent after identify_intent
                    if node_name == "identify_intent":
                        intent = node_output.get("intent", "chat")
                        yield _sse_event("intent", {
                            "intent": intent,
                            "agent": "orchestrator",
                            "session_id": session_id,
                        })

                    # Emit agent_start / agent_output for task nodes
                    elif node_name in _TASK_NODES:
                        yield _sse_event("agent_start", {
                            "agent": node_name,
                            "status": "running",
                        })

                        # Extract output summary
                        outputs = node_output.get("agent_outputs", [])
                        output_data: dict[str, Any] = {"agent": node_name}

                        if node_name == "teaching_design" and node_output.get("plan_variants"):
                            output_data["output"] = node_output["plan_variants"]
                            output_data["action"] = "plan_variants"
                            output_data["status"] = "success"
                        elif node_name == "teaching_design" and node_output.get("teaching_plan"):
                            output_data["output"] = node_output["teaching_plan"]
                            output_data["status"] = "success"
                        elif node_name in ("resource", "resource_question_parallel") and node_output.get("resources"):
                            output_data["output"] = node_output["resources"]
                            output_data["status"] = "success"
                            if node_output.get("question_set"):
                                output_data["question_set"] = node_output["question_set"]
                        elif outputs:
                            output_data["output"] = outputs[-1] if outputs else {}
                            output_data["status"] = outputs[-1].get("status", "done") if outputs else "done"
                        else:
                            output_data["status"] = "done"

                        yield _sse_event("agent_output", output_data)

                    # Aggregate node produces the final message
                    elif node_name == "aggregate":
                        final_state.update(node_output)

                    # Track state for final
                    if isinstance(node_output, dict):
                        for k, v in node_output.items():
                            if k in ("teaching_plan", "intent", "question_set",
                                     "grading_result", "analytics_report",
                                     "plan_variants", "selected_variant"):
                                final_state[k] = v
                            elif k == "resources" and isinstance(v, list):
                                final_state.setdefault("resources", [])
                                final_state["resources"].extend(v)
                            elif k == "messages" and isinstance(v, list):
                                final_state["messages"] = v

            # Emit final summary
            final_intent = final_state.get("intent", "")
            yield _sse_event("final", {
                "session_id": session_id,
                "intent": final_intent,
                "messages": final_state.get("messages", []),
                "teaching_plan": final_state.get("teaching_plan"),
                "plan_variants": final_state.get("plan_variants"),
                "resources": final_state.get("resources", []) if final_intent in ("find_resource", "generate_exam", "lesson_pipeline", "parallel") else [],
                "question_set": final_state.get("question_set") if final_intent in ("generate_exam", "lesson_pipeline", "parallel") else None,
                "grading_result": final_state.get("grading_result"),
                "analytics_report": final_state.get("analytics_report"),
            })

        except Exception as exc:
            logger.exception("SSE stream error")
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


# ── POST /agent/chat/sync (non-streaming fallback) ──────────


@router.post("/chat/sync", response_model=BaseResponse)
async def agent_chat_sync(
    req: ChatRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Non-streaming version: run full workflow and return JSON result."""
    session_id = req.session_id or uuid.uuid4().hex
    teacher_id = current_user.teacher_id or "" if current_user else ""

    initial_state: dict[str, Any] = {
        "user_message": req.message,
        "session_id": session_id,
        "course_id": req.course_id,
        "class_id": req.class_id or "",
        "teacher_id": teacher_id,
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }
    if req.context:
        filtered = {k: v for k, v in req.context.items() if k in _ALLOWED_CONTEXT_FIELDS}
        if len(filtered) < len(req.context):
            dropped = set(req.context.keys()) - _ALLOWED_CONTEXT_FIELDS
            logger.warning("Dropped disallowed context fields (sync): %s", dropped)
        initial_state.update(filtered)

    trace_config = build_trace_config(
        teacher_id=teacher_id,
        session_id=session_id,
        run_name="orchestrator-sync",
    )
    result = await orchestrator_workflow.ainvoke(initial_state, config=trace_config)

    return BaseResponse(
        code=200,
        message="success",
        data={
            "session_id": session_id,
            "intent": result.get("intent", ""),
            "messages": result.get("messages", []),
            "agent_outputs": result.get("agent_outputs", []),
            "teaching_plan": result.get("teaching_plan"),
            "resources": result.get("resources", []),
            "question_set": result.get("question_set"),
            "grading_result": result.get("grading_result"),
            "analytics_report": result.get("analytics_report"),
        },
    )


# ── GET /agent/status/{session_id} ───────────────────────────


@router.get("/status/{session_id}", response_model=BaseResponse)
async def get_session_status(session_id: str) -> BaseResponse:
    """Query the current status of an agent workflow session.

    Status values: routing, running, completed, error.
    """
    data = await redis_get_json(f"session:{session_id}")
    if data is None:
        raise HTTPException(status_code=404, detail=f"会话 {session_id} 不存在或已过期")

    return BaseResponse(
        code=200,
        message="success",
        data=data,
    )


# ── PATCH /agent/lesson-plan/{plan_id}/refine ────────────────


@router.patch("/lesson-plan/{plan_id}/refine", response_model=BaseResponse)
async def refine_lesson_plan(
    plan_id: str,
    req: RefineRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Refine an existing lesson plan by sending modification instructions.

    Loads the draft from Redis, runs teaching_design_node in refine mode,
    and returns the updated plan.
    """
    teacher_id = current_user.teacher_id or "" if current_user else ""

    # Load existing plan from Redis draft
    existing_plan = await load_plan_draft(plan_id)
    if existing_plan is None:
        raise HTTPException(status_code=404, detail=f"教案草稿 {plan_id} 不存在或已过期")

    # Build a minimal state for the refine call
    refine_state = {
        "user_message": req.instruction,
        "session_id": req.session_id,
        "course_id": current_user.course_id if current_user and hasattr(current_user, "course_id") else "",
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

    refine_trace_config = build_trace_config(
        teacher_id=teacher_id,
        session_id=req.session_id,
        intent="lesson_plan_refine",
        run_name="teaching-design-refine",
    )
    result = await teaching_design_node(refine_state, config=refine_trace_config)

    if result.get("errors"):
        return BaseResponse(
            code=500,
            message="教案修改失败",
            data={"errors": result["errors"]},
        )

    updated_plan = result.get("teaching_plan", existing_plan)

    # Collect refine instruction for dynamic profile update
    if teacher_id and req.instruction:
        try:
            r = get_redis()
            refine_key = f"refine_cmds:{teacher_id}:{plan_id}"
            await r.rpush(refine_key, req.instruction)
            await r.expire(refine_key, 86400)  # 24h TTL
        except Exception:
            logger.warning("Failed to collect refine command to Redis", exc_info=True)

    return BaseResponse(
        code=200,
        message="success",
        data={
            "plan_id": updated_plan.get("plan_id", plan_id),
            "updated_plan": updated_plan,
            "version": updated_plan.get("version", 1),
            "changes": [{
                "target": req.refine_target,
                "before": "（原教案）",
                "after": "（已按指令修改）",
            }],
        },
    )


# ── GET /agent/plans (teaching plan history) ─────────────────


@router.get("/plans", response_model=BaseResponse, summary="获取教案历史列表")
async def list_plans(
    limit: int = 20,
    status: Optional[str] = None,
    course_id: Optional[str] = None,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """List saved teaching plans from MongoDB."""
    teacher_id = current_user.teacher_id or "" if current_user else ""
    db = get_mongo_db()
    query: dict = {"teacher_id": teacher_id}
    if status:
        query["status"] = status
    if course_id:
        query["course_id"] = course_id
    cursor = db["teaching_plans"].find(
        query,
        {"_id": 0},
    ).sort("created_at", -1).limit(limit)
    plans = await cursor.to_list(length=limit)
    return BaseResponse(data=plans)


@router.get("/plans/{plan_id}", response_model=BaseResponse, summary="获取教案详情")
async def get_plan(
    plan_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Get a specific teaching plan by ID."""
    db = get_mongo_db()
    plan = await db["teaching_plans"].find_one(
        {"plan_id": plan_id},
        {"_id": 0},
    )
    if plan is None:
        raise HTTPException(status_code=404, detail=f"教案 {plan_id} 不存在")
    return BaseResponse(data=plan)


@router.delete("/plans/{plan_id}", response_model=BaseResponse, summary="删除教案")
async def delete_plan(
    plan_id: str,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> BaseResponse:
    """Delete a teaching plan."""
    teacher_id = current_user.teacher_id or "" if current_user else ""
    db = get_mongo_db()
    result = await db["teaching_plans"].delete_one(
        {"plan_id": plan_id, "teacher_id": teacher_id}
    )
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail=f"教案 {plan_id} 不存在或无权删除")
    return BaseResponse(message="教案已删除")
