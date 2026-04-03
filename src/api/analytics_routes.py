"""Analytics API routes: class learning analytics."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from src.agents.analytics import analytics_node
from src.agents.tools.analytics_tools import _kp_scores_from_grading
from src.agents.tracing import build_trace_config
from src.api.dependencies import get_current_user
from src.db.mongodb import MongoRepository
from src.models.response import BaseResponse
from src.models.user import UserInfo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/class/{class_id}/latest", response_model=BaseResponse)
async def get_latest_analytics(
    class_id: str,
    course_id: str = "",
    exam_id: str = "",
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Return the most recent cached analytics report for a class."""
    repo = MongoRepository("analytics_reports")
    filter_ = {"course_id": course_id, "class_id": class_id}
    if exam_id:
        filter_["exam_id"] = exam_id
    docs = await repo.find_many(
        filter_,
        projection={"_id": 0},
        limit=1,
        sort=[("created_at", -1)],
    )
    if docs and docs[0].get("report"):
        return BaseResponse(data={
            "analytics_report": docs[0]["report"],
            "cached_at": str(docs[0]["created_at"]),
        })
    return BaseResponse(data={"analytics_report": None})


@router.get("/class/{class_id}", response_model=BaseResponse)
async def get_class_analytics(
    class_id: str,
    course_id: str = "",
    exam_id: str = "",
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get learning analytics report for a class."""
    state = {
        "user_message": "分析班级学情",
        "teacher_id": current_user.teacher_id or "",
        "course_id": course_id,
        "class_id": class_id,
        "exam_id": exam_id,
        "session_id": uuid.uuid4().hex[:16],
        "agent_outputs": [],
        "errors": [],
    }

    trace_config = build_trace_config(
        teacher_id=current_user.teacher_id or "",
        session_id=state["session_id"],
        intent="class_analytics",
        run_name="analytics-class",
    )
    result = await analytics_node(state, config=trace_config)

    if result.get("analytics_report"):
        report = result["analytics_report"]
        report["class_id"] = class_id
        # Persist report to MongoDB
        try:
            repo = MongoRepository("analytics_reports")
            await repo.insert_one({
                "report_id": report.get("report_id", ""),
                "course_id": course_id,
                "class_id": class_id,
                "exam_id": exam_id,
                "report": report,
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            logger.warning("Failed to persist analytics report")
        return BaseResponse(data={"analytics_report": report})

    output = "学情分析失败"
    if result.get("agent_outputs"):
        output = result["agent_outputs"][0].get("output", output)
    return BaseResponse(code=500, message=output)


@router.get("/debug/kp-mastery", response_model=BaseResponse)
async def debug_kp_mastery(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Diagnostic endpoint: inspect KP mastery data pipeline."""
    diag = await _kp_scores_from_grading(course_id, debug=True)
    return BaseResponse(data=diag)
