"""Course API routes."""

from __future__ import annotations

import json
import os
import uuid

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.config.settings import get_settings
from src.db.mysql import get_async_session
from src.models.course import CourseCreate, CourseUpdate
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import course_service
from src.utils.logger import get_logger

router = APIRouter(prefix="/courses", tags=["courses"])
logger = get_logger(__name__)


async def _build_kg_and_index_task(
    file_path: str, file_type: str, course_id: str, course_name: str, teacher_id: str,
    resource_file_id: str = "", resource_ext: str = "", resource_title: str = "",
) -> None:
    """Background: build KG first, then index textbook (serial to avoid API rate limits)."""
    try:
        from src.services.knowledge_graph_builder import KnowledgeGraphBuilder

        builder = KnowledgeGraphBuilder()
        result = await builder.build_from_file(
            file_path=file_path,
            file_type=file_type,
            course_id=course_id,
            course_name=course_name,
            teacher_id=teacher_id,
        )

        # Index textbook into teaching_resources after KG completes
        index_msg = ""
        if resource_file_id:
            try:
                from src.api.resource_routes import _index_uploaded_resource
                await _index_uploaded_resource(
                    resource_file_id, file_path, resource_ext, course_id, resource_title,
                )
                index_msg = "；教材已索引为检索素材"
            except Exception:
                logger.exception("Textbook indexing failed after KG build for course %s", course_id)
                index_msg = "；教材索引失败"

        from src.services.notification_service import create_notification
        await create_notification(
            teacher_id, "agent", "教材处理完成",
            f"知识图谱：{result['topics']} 个知识点，来自 {result['chapters']} 个章节{index_msg}。",
        )
    except Exception as e:
        logger.exception("KG build failed for %s: %s", course_id, e)


async def _scan_course_resources(teacher_id: str, course_id: str) -> None:
    """Background: scan course resource directory."""
    try:
        from src.services.resource_scanner import ResourceScanner

        scanner = ResourceScanner()
        await scanner.scan_and_index(course_id=course_id, since_hours=0)
    except Exception as e:
        logger.error("Course resource scan failed for %s: %s", course_id, e)


@router.post("", response_model=BaseResponse, summary="Create course")
async def create_course(
    course_name: str = Form(...),
    class_ids: str = Form(default="[]"),
    semester: str = Form(default=""),
    subject_id: str = Form(default="SUB001"),
    textbook: UploadFile | None = File(default=None),
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> BaseResponse:
    """Create a new course. Accepts FormData to support optional textbook upload."""
    teacher_id = current_user.teacher_id or ""

    # Parse class_ids from JSON string
    try:
        parsed_class_ids = json.loads(class_ids) if class_ids else []
    except json.JSONDecodeError:
        parsed_class_ids = []

    data = CourseCreate(
        course_name=course_name,
        class_ids=parsed_class_ids,
        semester=semester,
        subject_id=subject_id,
    )

    try:
        new_course_id = await course_service.create_course(session, teacher_id, data)
        await session.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Handle textbook upload
    if textbook and textbook.filename:
        ext = textbook.filename.rsplit(".", 1)[-1].lower() if "." in textbook.filename else ""
        if ext in ("pdf", "pptx", "ppt"):
            settings = get_settings()
            textbook_dir = settings.get_course_textbook_dir(new_course_id)
            os.makedirs(textbook_dir, exist_ok=True)
            file_id = uuid.uuid4().hex[:16]
            safe_name = f"{file_id}_{textbook.filename}"
            file_path = os.path.join(textbook_dir, safe_name)

            content = await textbook.read()
            with open(file_path, "wb") as f:
                f.write(content)

            file_type = "pptx" if ext in ("pptx", "ppt") else "pdf"

            # Register textbook as a resource in MongoDB (indexing deferred to after KG build)
            from src.api.resource_routes import register_textbook_as_resource

            await register_textbook_as_resource(
                file_path=file_path,
                file_id=file_id,
                filename=textbook.filename,
                ext=ext,
                course_id=new_course_id,
                teacher_id=teacher_id,
                file_size=len(content),
            )
            title = textbook.filename.rsplit(".", 1)[0] if "." in textbook.filename else textbook.filename

            # Single background task: KG build → textbook index (serial to avoid API rate limits)
            background_tasks.add_task(
                _build_kg_and_index_task, file_path, file_type, new_course_id, course_name, teacher_id,
                resource_file_id=file_id, resource_ext=ext, resource_title=title,
            )
            background_tasks.add_task(
                _scan_course_resources, teacher_id, new_course_id,
            )

    return BaseResponse(data={"course_id": new_course_id})


@router.get("", response_model=BaseResponse, summary="List courses")
async def list_courses(
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """List courses for the current teacher."""
    teacher_id = current_user.teacher_id or ""
    courses = await course_service.get_teacher_courses(session, teacher_id)
    return BaseResponse(data=[c.model_dump() for c in courses])


@router.get("/{course_id}", response_model=BaseResponse, summary="Get course detail")
async def get_course(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get course detail with chapters and knowledge points."""
    course = await course_service.get_course_detail(session, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")
    return BaseResponse(data=course.model_dump())


@router.put("/{course_id}", response_model=BaseResponse, summary="Update course")
async def update_course(
    course_id: str,
    data: CourseUpdate,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Update a course."""
    teacher_id = current_user.teacher_id or ""
    try:
        ok = await course_service.update_course(session, course_id, teacher_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Course not found")
    await session.commit()
    return BaseResponse(data={"course_id": course_id, "message": "Course updated"})


@router.delete("/{course_id}", response_model=BaseResponse, summary="Delete course")
async def delete_course(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Delete a course."""
    teacher_id = current_user.teacher_id or ""
    ok = await course_service.delete_course(session, course_id, teacher_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Course not found")
    await session.commit()
    return BaseResponse(message="Course deleted")


@router.get(
    "/{course_id}/chapters",
    response_model=BaseResponse,
    summary="List chapters",
)
async def list_chapters(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Get chapter list with knowledge point counts."""
    chapters = await course_service.get_course_chapters(session, course_id)
    return BaseResponse(data=[c.model_dump() for c in chapters])
