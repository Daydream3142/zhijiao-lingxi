"""Student-side stub API routes.

All endpoints return 501 with mock data schemas, as per PLAN.md P3.5.
The student frontend is not yet implemented; these stubs define the
contract and allow OpenAPI documentation to be generated.
"""

from __future__ import annotations

from fastapi import APIRouter

from src.models.response import BaseResponse

router = APIRouter(prefix="/student", tags=["student (stub)"])

_NOT_IMPLEMENTED = "学生端接口尚未实现"

# ── Mock data ────────────────────────────────────────────────

_MOCK_ASSIGNMENTS = [
    {
        "assignment_id": "ASSIGN001",
        "course_id": "CRS001",
        "content": "第1章课后作业",
        "deadline": "2026-03-15T23:59:00Z",
        "status": "pending",
        "score": None,
    },
    {
        "assignment_id": "ASSIGN002",
        "course_id": "CRS001",
        "content": "第2章课后作业",
        "deadline": "2026-03-22T23:59:00Z",
        "status": "graded",
        "score": 85,
    },
]

_MOCK_STUDENT_ANALYTICS = {
    "student_id": "USR_S001",
    "course_id": "CRS001",
    "overall_score": 78.5,
    "knowledge_mastery": [
        {"topic_id": "TP001", "title": "工程的定义与特征", "mastery": 0.85},
        {"topic_id": "TP002", "title": "工程师的角色与责任", "mastery": 0.72},
        {"topic_id": "TP004", "title": "伦理学基本概念", "mastery": 0.60},
    ],
    "behavior_summary": {
        "total_study_minutes": 320,
        "avg_daily_minutes": 15.2,
        "active_days": 21,
    },
    "strengths": ["工程的定义与特征", "工程师的角色与责任"],
    "weaknesses": ["伦理学基本概念", "伦理决策框架"],
}

_MOCK_LEARNING_PATH = {
    "student_id": "USR_S001",
    "course_id": "CRS001",
    "current_stage": "CH03",
    "recommended_path": [
        {"topic_id": "TP004", "title": "伦理学基本概念", "priority": "high", "reason": "薄弱知识点，建议优先复习"},
        {"topic_id": "TP007", "title": "伦理决策框架", "priority": "high", "reason": "前置知识不牢固"},
        {"topic_id": "TP008", "title": "职业道德基本准则", "priority": "medium", "reason": "按教学进度推荐"},
    ],
    "estimated_hours": 6.5,
}


# ── Stub endpoints ──────────────────────────────────────────


@router.get(
    "/assignments/{student_id}",
    response_model=BaseResponse,
    summary="获取学生作业列表（预留）",
    description="返回指定学生的所有作业及其状态。当前返回 Mock 数据。",
)
async def get_student_assignments(student_id: str) -> BaseResponse:
    """Stub: return mock assignment list for a student."""
    return BaseResponse(code=501, message=_NOT_IMPLEMENTED, data=_MOCK_ASSIGNMENTS)


@router.post(
    "/submit/{assignment_id}",
    response_model=BaseResponse,
    summary="提交作业（预留）",
    description="学生提交指定作业的答案。当前返回 Mock 确认。",
)
async def submit_assignment(assignment_id: str, content: str = "") -> BaseResponse:
    """Stub: acknowledge assignment submission."""
    return BaseResponse(
        code=501,
        message=_NOT_IMPLEMENTED,
        data={
            "assignment_id": assignment_id,
            "status": "submitted",
            "submitted_content": content[:100] if content else "(empty)",
        },
    )


@router.get(
    "/analytics/{student_id}",
    response_model=BaseResponse,
    summary="获取学生个人学情分析（预留）",
    description="返回指定学生的个人学情分析报告，包括知识掌握度、行为统计、优劣势。当前返回 Mock 数据。",
)
async def get_student_analytics(student_id: str, course_id: str = "") -> BaseResponse:
    """Stub: return mock student analytics."""
    data = {**_MOCK_STUDENT_ANALYTICS, "student_id": student_id}
    if course_id:
        data["course_id"] = course_id
    return BaseResponse(code=501, message=_NOT_IMPLEMENTED, data=data)


@router.get(
    "/learning-path/{student_id}",
    response_model=BaseResponse,
    summary="获取学生个性化学习路径（预留）",
    description="基于知识图谱和学情数据，为学生推荐个性化学习路径。当前返回 Mock 数据。",
)
async def get_learning_path(student_id: str, course_id: str = "") -> BaseResponse:
    """Stub: return mock learning path recommendation."""
    data = {**_MOCK_LEARNING_PATH, "student_id": student_id}
    if course_id:
        data["course_id"] = course_id
    return BaseResponse(code=501, message=_NOT_IMPLEMENTED, data=data)
