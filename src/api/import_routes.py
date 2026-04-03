"""Data import API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from src.api.dependencies import get_current_user
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import import_service
from src.utils.operation_log import log_operation

router = APIRouter(prefix="/import", tags=["import"])


@router.post("/students", response_model=BaseResponse, summary="导入学生名单")
async def import_students(
    class_id: str,
    file: UploadFile = File(...),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Import student list from Excel."""
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="请上传 Excel 文件")
    content = await file.read()
    count = await import_service.import_students(content, class_id)
    await log_operation(current_user.user_id, "导入学生", f"班级 {class_id}，导入 {count} 人")
    return BaseResponse(data={"imported_count": count, "message": f"成功导入 {count} 名学生"})


@router.post("/scores", response_model=BaseResponse, summary="导入成绩")
async def import_scores(
    course_id: str,
    file: UploadFile = File(...),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Import scores from Excel."""
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="请上传 Excel 文件")
    content = await file.read()
    count = await import_service.import_scores(content, course_id)
    await log_operation(current_user.user_id, "导入成绩", f"课程 {course_id}，{count} 条")
    return BaseResponse(data={"imported_count": count})


@router.post("/answers", response_model=BaseResponse, summary="导入答卷")
async def import_answers(
    exam_set_id: str,
    file: UploadFile = File(...),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Import student answers from Excel."""
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="请上传 Excel 文件")
    content = await file.read()
    count = await import_service.import_answers(content, exam_set_id)
    await log_operation(current_user.user_id, "导入答卷", f"试卷 {exam_set_id}，{count} 份")
    return BaseResponse(data={"imported_count": count, "message": f"成功导入 {count} 份答卷"})


@router.get("/templates/{template_type}", summary="下载导入模板")
async def download_template(
    template_type: str,
    current_user: UserInfo = Depends(get_current_user),
) -> StreamingResponse:
    """Download an Excel import template."""
    if template_type not in ("students", "answers", "scores"):
        raise HTTPException(status_code=400, detail="无效的模板类型")
    data = import_service.get_import_template(template_type)
    import io
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{template_type}_template.xlsx"'},
    )
