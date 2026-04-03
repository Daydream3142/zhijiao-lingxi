"""Knowledge Graph API routes: build, query topics, query relationships."""

from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile

from src.api.dependencies import get_current_user
from src.config.settings import get_settings
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.utils.logger import get_logger

router = APIRouter(prefix="/knowledge-graph", tags=["knowledge-graph"])
logger = get_logger(__name__)


async def _build_kg_and_index_task(
    file_path: str,
    file_type: str,
    course_id: str,
    course_name: str,
    teacher_id: str,
    textbook_id: str = "",
    merge_mode: str = "auto",
    resource_file_id: str = "",
    resource_ext: str = "",
    resource_title: str = "",
) -> None:
    """Background: build KG first, then index textbook (serial to avoid API rate limits)."""
    try:
        # Step 1: Build knowledge graph
        from src.services.knowledge_graph_builder import KnowledgeGraphBuilder

        builder = KnowledgeGraphBuilder()
        result = await builder.build_from_file(
            file_path=file_path,
            file_type=file_type,
            course_id=course_id,
            course_name=course_name,
            teacher_id=teacher_id,
            textbook_id=textbook_id,
            merge_mode=merge_mode,
        )

        # Step 2: Index textbook into teaching_resources (after KG to avoid Embedding API rate limits)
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

        # Step 3: Notify teacher
        from src.services.notification_service import create_notification
        await create_notification(
            teacher_id, "agent", "教材处理完成",
            f"知识图谱：{result['topics']} 个知识点，"
            f"{result['relationships']} 条关系，来自 {result['chapters']} 个章节{index_msg}。",
        )
    except Exception as e:
        logger.exception("KG build failed for course %s", course_id)
        try:
            from src.services.notification_service import create_notification
            await create_notification(
                teacher_id, "system", "Knowledge graph build failed",
                f"Error: {e}",
            )
        except Exception:
            pass


@router.post("/build", response_model=BaseResponse, summary="Upload textbook and build KG")
async def build_knowledge_graph(
    file: UploadFile = File(...),
    course_id: str = Form(...),
    course_name: str = Form(default=""),
    role: str = Form(default="primary"),
    merge_mode: str = Form(default="auto"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Upload a textbook file and trigger background KG construction."""
    from datetime import datetime, timezone

    from src.db.mongodb import get_mongo_db

    teacher_id = current_user.teacher_id or ""
    settings = get_settings()

    if not file.filename:
        raise HTTPException(400, "No file provided")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ("pdf", "pptx", "ppt"):
        raise HTTPException(400, f"Unsupported file type: {ext}. Use PDF or PPTX.")

    # Save to textbook directory
    textbook_dir = settings.get_course_textbook_dir(course_id)
    os.makedirs(textbook_dir, exist_ok=True)
    file_id = uuid.uuid4().hex[:16]
    safe_name = f"{file_id}_{file.filename}"
    file_path = os.path.join(textbook_dir, safe_name)

    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    file_type = "pptx" if ext in ("pptx", "ppt") else "pdf"

    # Create textbook record in MongoDB
    textbook_id = uuid.uuid4().hex[:16]
    db = get_mongo_db()
    await db["textbooks"].insert_one({
        "textbook_id": textbook_id,
        "course_id": course_id,
        "teacher_id": teacher_id,
        "filename": file.filename,
        "file_path": file_path,
        "file_type": file_type,
        "role": role,
        "kg_built": False,
        "topic_count": 0,
        "relationship_count": 0,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    # Register textbook as a resource in MongoDB (indexing deferred to after KG build)
    from src.api.resource_routes import register_textbook_as_resource

    await register_textbook_as_resource(
        file_path=file_path,
        file_id=file_id,
        filename=file.filename,
        ext=ext,
        course_id=course_id,
        teacher_id=teacher_id,
        file_size=len(content),
    )
    title = file.filename.rsplit(".", 1)[0] if "." in file.filename else file.filename

    # Single background task: KG build → textbook index (serial to avoid API rate limits)
    background_tasks.add_task(
        _build_kg_and_index_task, file_path, file_type, course_id,
        course_name or course_id, teacher_id,
        textbook_id, merge_mode,
        resource_file_id=file_id, resource_ext=ext, resource_title=title,
    )

    return BaseResponse(data={
        "status": "building",
        "message": "Knowledge graph construction started in background",
        "file_path": file_path,
        "textbook_id": textbook_id,
        "merge_mode": merge_mode,
    })


@router.get("/topics/{course_id}", response_model=BaseResponse, summary="Get knowledge topics")
async def get_topics(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Query knowledge points for a course from Neo4j."""
    from src.db.neo4j_client import execute_query

    records = await execute_query(
        """
        MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
        RETURN t.topic_id AS topic_id,
               t.title AS title,
               t.description AS description,
               t.keywords AS keywords,
               t.difficulty AS difficulty,
               t.bloom_level AS bloom_level,
               t.chapter_number AS chapter_number,
               t.chapter_title AS chapter_title
        ORDER BY t.chapter_number, t.topic_id
        """,
        {"cid": course_id},
    )
    return BaseResponse(data=records)


@router.get(
    "/relationships/{course_id}",
    response_model=BaseResponse,
    summary="Get knowledge relationships",
)
async def get_relationships(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Query knowledge point relationships for a course from Neo4j."""
    from src.db.neo4j_client import execute_query

    records = await execute_query(
        """
        MATCH (c:Course {course_id: $cid})-[:COVERS]->(t1:Topic)
        MATCH (t1)-[r]->(t2:Topic)
        WHERE type(r) <> 'COVERS'
        RETURN t1.topic_id AS from_id,
               t1.title AS from_title,
               type(r) AS relation,
               r.reason AS reason,
               t2.topic_id AS to_id,
               t2.title AS to_title
        """,
        {"cid": course_id},
    )
    return BaseResponse(data=records)


@router.get(
    "/textbooks/{course_id}",
    response_model=BaseResponse,
    summary="List textbooks for a course",
)
async def list_textbooks(
    course_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """List all uploaded textbooks for a course from MongoDB."""
    from src.db.mongodb import get_mongo_db

    db = get_mongo_db()
    cursor = db["textbooks"].find(
        {"course_id": course_id},
        {"_id": 0},
    ).sort("created_at", -1)
    textbooks = await cursor.to_list(length=50)
    return BaseResponse(data=textbooks)


@router.delete(
    "/textbooks/{textbook_id}",
    response_model=BaseResponse,
    summary="Delete a textbook record",
)
async def delete_textbook(
    textbook_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete a textbook record from MongoDB."""
    from src.db.mongodb import get_mongo_db

    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()
    result = await db["textbooks"].delete_one(
        {"textbook_id": textbook_id, "teacher_id": teacher_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="教材记录不存在或无权删除")
    return BaseResponse(message="教材记录已删除")
