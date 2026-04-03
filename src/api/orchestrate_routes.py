"""Orchestration API routes: explicit multi-agent pipeline execution."""

from __future__ import annotations

import json
import uuid
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agents.orchestrator import build_orchestration_graph
from src.agents.tracing import build_trace_config
from src.api.dependencies import get_current_user
from src.db.redis_client import redis_get_json
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/orchestrate", tags=["orchestrate"])


class OrchestratePipelineRequest(BaseModel):
    """POST /orchestrate request body."""

    message: str = Field(..., description="用户输入消息")
    pipeline: list[str] = Field(
        default_factory=lambda: ["teaching_design"],
        description="要执行的 Agent 管道，如 ['teaching_design', 'resource', 'question']",
    )
    session_id: Optional[str] = None
    course_id: str = Field(default="CRS001", description="课程 ID")
    class_id: Optional[str] = Field(default=None, description="班级 ID")


def _sse_event(event: str, data: Any) -> str:
    """Format a single SSE event."""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


@router.post("")
async def orchestrate_pipeline(
    req: OrchestratePipelineRequest,
    current_user: Optional[UserInfo] = Depends(get_current_user),
) -> StreamingResponse:
    """Execute an explicit multi-agent pipeline via SSE streaming.

    Unlike /agent/chat which uses LLM intent classification, this endpoint
    accepts a deterministic `pipeline` list of agent names to execute.
    """
    session_id = req.session_id or uuid.uuid4().hex
    teacher_id = current_user.teacher_id or "" if current_user else ""

    initial_state = {
        "user_message": req.message,
        "session_id": session_id,
        "course_id": req.course_id,
        "class_id": req.class_id or "",
        "teacher_id": teacher_id,
        "pipeline": req.pipeline,
        "messages": [],
        "agent_outputs": [],
        "errors": [],
        "resources": [],
    }

    async def _event_stream() -> AsyncIterator[str]:
        """Stream pipeline events as SSE."""
        graph = build_orchestration_graph(pipeline=req.pipeline).compile()
        trace_config = build_trace_config(
            teacher_id=teacher_id,
            session_id=session_id,
            run_name=f"orchestrate-{'_'.join(req.pipeline)}",
        )

        try:
            yield _sse_event("pipeline_start", {
                "session_id": session_id,
                "pipeline": req.pipeline,
            })

            async for event in graph.astream(initial_state, config=trace_config, stream_mode="updates"):
                for node_name, node_output in event.items():
                    if node_name == "load_memory":
                        continue
                    if node_name == "aggregate":
                        yield _sse_event("final", {
                            "session_id": session_id,
                            "messages": node_output.get("messages", []),
                        })
                    else:
                        yield _sse_event("agent_output", {
                            "agent": node_name,
                            "status": "success",
                            "output": node_output.get("teaching_plan")
                            or node_output.get("question_set")
                            or node_output.get("grading_result")
                            or node_output.get("analytics_report")
                            or node_output.get("resources")
                            or node_output.get("agent_outputs", []),
                        })

        except Exception as exc:
            logger.exception("Orchestrate pipeline error")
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


@router.get("/status/{session_id}", response_model=BaseResponse)
async def get_pipeline_status(session_id: str) -> BaseResponse:
    """Query the current status of a pipeline execution."""
    data = await redis_get_json(f"session:{session_id}")
    if data is None:
        return BaseResponse(code=404, message=f"会话 {session_id} 不存在或已过期")
    return BaseResponse(data=data)
