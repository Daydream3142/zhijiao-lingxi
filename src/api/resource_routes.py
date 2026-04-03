"""Resource management API routes.

Provides search, detail, upload, scan, favorites, category, and file download endpoints.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime, timezone
from typing import AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.api.dependencies import get_current_user, get_current_user_optional
from src.config.settings import get_settings
from src.models.resource import ResourceSearchQuery
from src.models.response import BaseResponse
from src.models.user import UserInfo
from src.services import resource_service
from src.utils.logger import get_logger

router = APIRouter(prefix="/resources", tags=["resources"])
logger = get_logger(__name__)

# ── Type mapping ────────────────────────────────────────────

_TYPE_DIR_MAP: dict[str, tuple[str, str]] = {
    "pdf": ("document", "documents"),
    "docx": ("document", "documents"),
    "doc": ("document", "documents"),
    "txt": ("document", "documents"),
    "pptx": ("ppt", "ppt"),
    "mp4": ("video", "videos"),
    "avi": ("video", "videos"),
    "mov": ("video", "videos"),
    "mp3": ("audio", "audio"),
    "wav": ("audio", "audio"),
    "jpg": ("image", "images"),
    "jpeg": ("image", "images"),
    "png": ("image", "images"),
}


# ── Pydantic models for request bodies ──────────────────────


class SaveWebResourceRequest(BaseModel):
    """Request body for saving a web resource."""

    title: str
    url: str
    resource_type: str = "document"
    source_site: str = ""
    snippet: str = ""
    course_id: str = ""
    chapter: str = ""
    knowledge_points: list[str] = Field(default_factory=list)


async def register_textbook_as_resource(
    file_path: str,
    file_id: str,
    filename: str,
    ext: str,
    course_id: str,
    teacher_id: str,
    file_size: int,
) -> None:
    """Register a textbook file as a resource in MongoDB and queue indexing."""
    from src.db.mongodb import get_mongo_db

    resource_type, _ = _TYPE_DIR_MAP.get(ext, ("document", "documents"))
    title = filename.rsplit(".", 1)[0] if "." in filename else filename
    db = get_mongo_db()
    doc = {
        "resource_id": file_id,
        "title": title,
        "resource_type": resource_type,
        "format": ext,
        "file_path": file_path,
        "file_size": file_size,
        "source": "textbook",
        "uploaded_by": teacher_id,
        "course_id": course_id,
        "metadata": {
            "course_id": course_id,
            "title": title,
            "description": "课程教材",
            "upload_time": datetime.now(timezone.utc).isoformat(),
        },
        "indexed": False,
    }
    await db["resource_contents"].insert_one(doc)


# ── Search ──────────────────────────────────────────────────


@router.get(
    "/search",
    response_model=BaseResponse,
    summary="Search teaching resources",
)
async def search_resources(
    q: str = "",
    resource_type: str | None = None,
    course_id: str | None = None,
    chapter: str | None = None,
    difficulty: str | None = None,
    limit: int = 20,
    offset: int = 0,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Search teaching resources from MongoDB resource_contents."""
    from src.db.mongodb import get_mongo_db

    db = get_mongo_db()
    query_filter: dict = {}

    if q:
        query_filter["$or"] = [
            {"metadata.title": {"$regex": q, "$options": "i"}},
            {"metadata.description": {"$regex": q, "$options": "i"}},
            {"title": {"$regex": q, "$options": "i"}},
        ]
    if resource_type:
        query_filter["resource_type"] = resource_type
    if course_id:
        # Include shared resources when filtering by course
        query_filter["$and"] = query_filter.get("$and", [])
        query_filter.setdefault("$and", []).append(
            {"$or": [
                {"course_id": course_id},
                {"course_id": "shared"},
                {"metadata.course_id": course_id},
                {"metadata.course_id": "shared"},
            ]}
        )
    if chapter:
        query_filter["metadata.chapter"] = chapter
    if difficulty:
        query_filter["metadata.difficulty"] = difficulty

    total = await db["resource_contents"].count_documents(query_filter)
    docs = await db["resource_contents"].find(
        query_filter, {"_id": 0},
    ).skip(offset).limit(limit).to_list(length=limit)

    results = []
    for doc in docs:
        meta = doc.get("metadata", {})
        results.append({
            "resource_id": doc.get("resource_id", ""),
            "title": doc.get("title", "") or meta.get("title", ""),
            "description": meta.get("description", ""),
            "resource_type": doc.get("resource_type", "document"),
            "format": doc.get("format", "") or meta.get("format", ""),
            "difficulty": meta.get("difficulty", ""),
            "chapter": meta.get("chapter", ""),
            "source": doc.get("source", "") or meta.get("source", ""),
            "rating": meta.get("rating", 0),
            "usage_count": meta.get("usage_count", 0),
            "knowledge_points": meta.get("knowledge_points", []),
            "course_id": doc.get("course_id", "") or meta.get("course_id", ""),
            "source_url": doc.get("source_url", ""),
            "file_size": doc.get("file_size", 0),
        })

    return BaseResponse(
        data={"results": results, "total": total, "query": q, "has_more": offset + limit < total},
    )


# ── Favorites & Categories (before /{resource_id} to avoid path conflicts) ──


@router.get("/favorites", response_model=BaseResponse, summary="Get favorites")
async def get_favorites(
    limit: int = 50,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get the current user's favorited resources."""
    favorites = await resource_service.get_user_favorites(
        current_user.user_id, limit,
    )
    return BaseResponse(data=favorites)


@router.get("/categories", response_model=BaseResponse, summary="Get categories")
async def get_categories(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get resource type/category list with counts."""
    categories = await resource_service.get_resource_categories()
    return BaseResponse(data=categories)


# ── Scan ────────────────────────────────────────────────────


@router.post("/scan", response_model=BaseResponse, summary="Trigger resource scan")
async def scan_resources(
    course_id: str = "",
    current_user: UserInfo = Depends(get_current_user),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> BaseResponse:
    """Manually trigger resource directory scan."""
    teacher_id = current_user.teacher_id or ""
    background_tasks.add_task(_manual_scan, teacher_id, course_id)
    return BaseResponse(message="Scan started. You will be notified when complete.")


async def _manual_scan(teacher_id: str, course_id: str) -> None:
    """Background task for manual scan."""
    try:
        from src.services.resource_scanner import ResourceScanner

        scanner = ResourceScanner()
        result = await scanner.scan_and_index(course_id=course_id, since_hours=0)
        if result["new"] > 0:
            from src.services.notification_service import create_notification
            await create_notification(
                teacher_id, "resource_indexed", "Resource scan complete",
                f"Found {result['new']} new resources, {result['failed']} failed",
            )
    except Exception as e:
        logger.error("Manual scan failed: %s", e)


# ── Upload ──────────────────────────────────────────────────


@router.post("/upload", response_model=BaseResponse, summary="Upload teaching resource")
async def upload_resource(
    file: UploadFile = File(...),
    course_id: str = Form(...),
    chapter: str = Form(default=""),
    knowledge_points: str = Form(default="[]"),
    current_user: UserInfo = Depends(get_current_user),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> BaseResponse:
    """Upload a teaching resource file to course-isolated storage."""
    from src.db.mongodb import get_mongo_db

    teacher_id = current_user.teacher_id or ""
    settings = get_settings()
    db = get_mongo_db()

    if not file.filename:
        raise HTTPException(400, "No file provided")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext == "ppt":
        raise HTTPException(
            400,
            "不支持旧版 .ppt 格式，请使用 PowerPoint 将文件另存为 .pptx 格式后再上传",
        )
    if ext not in _TYPE_DIR_MAP:
        raise HTTPException(400, f"Unsupported file type: {ext}")

    resource_type, subdir = _TYPE_DIR_MAP[ext]
    resource_id = uuid.uuid4().hex[:16]
    safe_filename = f"{resource_id}_{file.filename}"

    # Save to course resource directory
    resource_dir = settings.get_course_resource_dir(course_id)
    file_path = os.path.join(resource_dir, subdir, safe_filename)
    os.makedirs(os.path.join(resource_dir, subdir), exist_ok=True)

    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    # Parse knowledge points
    try:
        kps = json.loads(knowledge_points) if knowledge_points else []
    except json.JSONDecodeError:
        kps = []

    # Write to MongoDB
    doc = {
        "resource_id": resource_id,
        "title": file.filename.rsplit(".", 1)[0] if "." in file.filename else file.filename,
        "resource_type": resource_type,
        "format": ext,
        "file_path": file_path,
        "file_size": len(content),
        "source": "teacher_upload",
        "uploaded_by": teacher_id,
        "course_id": course_id,
        "metadata": {
            "course_id": course_id,
            "chapter": chapter,
            "knowledge_points": kps,
            "upload_time": datetime.now(timezone.utc).isoformat(),
        },
        "indexed": False,
    }
    await db["resource_contents"].insert_one(doc)

    # Background: extract text and index
    background_tasks.add_task(_index_uploaded_resource, resource_id, file_path, ext, course_id, doc["title"])

    return BaseResponse(data={"resource_id": resource_id, "status": "uploading_and_indexing"})


async def _index_uploaded_resource(
    resource_id: str, file_path: str, ext: str, course_id: str, title: str,
) -> None:
    """Background task: extract text and index an uploaded resource."""
    try:
        from src.db.mongodb import get_mongo_db
        from src.rag.indexer import index_resource
        from src.utils.text_extractor import extract_text_from_file

        text = extract_text_from_file(file_path, ext)
        if text.strip():
            await index_resource(
                resource_id=resource_id,
                content=text,
                metadata={"course_id": course_id, "title": title, "resource_type": ext},
            )
            db = get_mongo_db()
            await db["resource_contents"].update_one(
                {"resource_id": resource_id},
                {"$set": {"indexed": True}},
            )
    except Exception as e:
        logger.error("Failed to index uploaded resource %s: %s", resource_id, e)


# ── Save web resource ──────────────────────────────────────


@router.post("/save-from-web", response_model=BaseResponse, summary="Save web resource")
async def save_web_resource(
    request: SaveWebResourceRequest,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Save a web resource's metadata (no file download)."""
    from src.db.chroma import TEACHING_RESOURCES, get_collection
    from src.db.mongodb import get_mongo_db

    teacher_id = current_user.teacher_id or ""
    db = get_mongo_db()
    resource_id = uuid.uuid4().hex[:16]

    doc = {
        "resource_id": resource_id,
        "title": request.title,
        "resource_type": request.resource_type,
        "source": "web_saved",
        "source_url": request.url,
        "source_site": request.source_site,
        "snippet": request.snippet,
        "file_path": None,
        "uploaded_by": teacher_id,
        "course_id": request.course_id,
        "metadata": {
            "course_id": request.course_id,
            "chapter": request.chapter,
            "knowledge_points": request.knowledge_points,
            "saved_time": datetime.now(timezone.utc).isoformat(),
        },
        "indexed": True,
    }
    await db["resource_contents"].insert_one(doc)

    # Embed snippet into ChromaDB
    if request.snippet:
        embed_text = f"{request.title}. {request.snippet}"
        collection = get_collection(TEACHING_RESOURCES)
        collection.upsert(
            ids=[f"{resource_id}_web"],
            documents=[embed_text],
            metadatas=[{
                "resource_id": resource_id,
                "resource_type": request.resource_type,
                "source": "web_saved",
                "course_id": request.course_id or "",
                "title": request.title,
            }],
        )

    return BaseResponse(data={"resource_id": resource_id})


# ── Detail ──────────────────────────────────────────────────


@router.get("/{resource_id}", response_model=BaseResponse, summary="Get resource detail")
async def get_resource_detail(
    resource_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get resource detail by ID from MongoDB."""
    from src.db.mongodb import get_mongo_db

    db = get_mongo_db()
    doc = await db["resource_contents"].find_one(
        {"resource_id": resource_id}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Resource not found")

    meta = doc.get("metadata", {})
    data = {
        "resource_id": doc.get("resource_id", ""),
        "title": doc.get("title", "") or meta.get("title", ""),
        "description": meta.get("description", ""),
        "resource_type": doc.get("resource_type", "document"),
        "format": doc.get("format", "") or meta.get("format", ""),
        "difficulty": meta.get("difficulty", ""),
        "chapter": meta.get("chapter", ""),
        "knowledge_points": meta.get("knowledge_points", []),
        "source": doc.get("source", "") or meta.get("source", ""),
        "rating": meta.get("rating", 0),
        "usage_count": meta.get("usage_count", 0),
        "course_id": doc.get("course_id", "") or meta.get("course_id", ""),
        "file_path": doc.get("file_path"),
        "source_url": doc.get("source_url"),
        "file_size": doc.get("file_size", 0),
        "indexed": doc.get("indexed", False),
    }
    return BaseResponse(data=data)


# ── File download / preview ──────────────────────────────────

_MEDIA_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "mp4": "video/mp4",
    "avi": "video/x-msvideo",
    "mov": "video/quicktime",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "txt": "text/plain",
}


def _get_media_type(fmt: str) -> str:
    """Return MIME type for a file format string."""
    return _MEDIA_TYPES.get(fmt.lower(), "application/octet-stream")


async def _get_user_from_token_param(token: str) -> UserInfo:
    """Authenticate user from a query-string token (for iframe/img/video preview)."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.db.mysql import async_session_factory
    from src.services.auth_service import decode_access_token, get_user_info

    payload = decode_access_token(token)
    user_id: str | None = payload.get("sub")
    if user_id is None:
        raise HTTPException(401, "Invalid token")
    async with async_session_factory() as session:
        return await get_user_info(session, user_id)


@router.get("/{resource_id}/file", summary="Download or preview resource file", response_model=None)
async def get_resource_file(
    resource_id: str,
    preview: bool = Query(False, description="If true, serve inline for preview"),
    token: str | None = Query(None, description="Bearer token alternative for iframe/media preview"),
    current_user: UserInfo | None = Depends(get_current_user_optional),
):
    """Download a resource file, preview inline, or redirect to web URL."""
    from src.db.mongodb import get_mongo_db

    # Allow token query param as auth fallback (for iframe/img/video src)
    if current_user is None and token:
        current_user = await _get_user_from_token_param(token)
    if current_user is None:
        raise HTTPException(401, "Authentication required")

    db = get_mongo_db()
    doc = await db["resource_contents"].find_one({"resource_id": resource_id})
    if not doc:
        raise HTTPException(404, "Resource not found")

    if doc.get("file_path") and os.path.exists(doc["file_path"]):
        filename = f"{doc.get('title', resource_id)}.{doc.get('format', '')}"
        fmt = doc.get("format", "")
        if preview:
            return FileResponse(
                doc["file_path"],
                filename=filename,
                media_type=_get_media_type(fmt),
                content_disposition_type="inline",
            )
        return FileResponse(doc["file_path"], filename=filename)
    elif doc.get("source_url"):
        return RedirectResponse(url=doc["source_url"])
    else:
        raise HTTPException(404, "File not available")


# ── Favorite toggle ─────────────────────────────────────────


@router.post("/{resource_id}/favorite", response_model=BaseResponse, summary="Toggle favorite")
async def toggle_favorite(
    resource_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Toggle favorite status for a resource."""
    result = await resource_service.toggle_favorite(
        current_user.user_id, resource_id,
    )
    msg = "Favorited" if result["favorited"] else "Unfavorited"
    return BaseResponse(message=msg, data=result)


# ── AI Search Session Management ────────────────────────────


@router.get("/ai-search/sessions", response_model=BaseResponse, summary="获取当前教师的所有搜索会话")
async def list_search_sessions(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """List all active AI search sessions for the current teacher."""
    from src.services.search_session_service import list_sessions

    sessions = await list_sessions(current_user.user_id)
    return BaseResponse(data=[
        {
            "session_id": s.session_id,
            "topic_focus": s.topic_focus,
            "turn_count": s.turn_count,
            "previous_queries": s.previous_queries[-3:],
            "last_active": s.last_active.isoformat(),
        }
        for s in sessions
    ])


@router.get("/ai-search/sessions/{session_id}", response_model=BaseResponse, summary="获取指定搜索会话详情")
async def get_search_session_detail(
    session_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get detailed session info including per-turn resources for chat rebuild."""
    from src.db.mongodb import get_mongo_db
    from src.services.search_session_service import get_session

    session = await get_session(current_user.user_id, session_id)
    if not session:
        raise HTTPException(404, "会话不存在或已过期")

    # Collect all local resource IDs across turns
    all_local_ids: list[str] = []
    for record in session.recommended_history:
        all_local_ids.extend(record.get("resource_ids", []))

    # Batch query MongoDB for local resource metadata
    local_map: dict[str, dict] = {}
    if all_local_ids:
        db = get_mongo_db()
        cursor = db["resource_contents"].find(
            {"resource_id": {"$in": list(set(all_local_ids))}},
            {"_id": 0, "resource_id": 1, "title": 1, "resource_type": 1,
             "source_url": 1, "metadata": 1},
        )
        async for doc in cursor:
            rid = doc.get("resource_id", "")
            meta = doc.get("metadata", {})
            local_map[rid] = {
                "resource_id": rid,
                "title": doc.get("title", "") or meta.get("title", rid),
                "description": meta.get("description", ""),
                "resource_type": doc.get("resource_type", "document"),
                "source_url": doc.get("source_url", ""),
            }

    # Build per-turn data
    turns = []
    for record in session.recommended_history:
        resources = []
        # Local resources
        for rid in record.get("resource_ids", []):
            if rid in local_map:
                resources.append(local_map[rid])
        # Web resources (stored inline)
        for wr in record.get("web_resources", []):
            resources.append({
                "title": wr.get("title", ""),
                "description": wr.get("description", ""),
                "resource_type": wr.get("resource_type", "document"),
                "source_url": wr.get("url", ""),
            })
        turns.append({
            "query": record.get("query", ""),
            "resources": resources,
        })

    return BaseResponse(data={
        "session_id": session.session_id,
        "turn_count": session.turn_count,
        "topic_focus": session.topic_focus,
        "turns": turns,
    })


@router.delete("/ai-search/sessions/{session_id}", response_model=BaseResponse, summary="删除指定搜索会话")
async def delete_search_session(
    session_id: str,
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Delete a specific AI search session."""
    from src.services.search_session_service import delete_session

    await delete_session(current_user.user_id, session_id)
    return BaseResponse(data=None)


# ── AI Search (SSE) ────────────────────────────────────────


@router.post("/ai-search", summary="AI resource search (SSE)")
async def ai_search(
    query: ResourceSearchQuery,
    current_user: UserInfo = Depends(get_current_user),
) -> StreamingResponse:
    """AI-powered resource search using ReAct Agent, streamed via SSE."""
    from src.agents.resource import (
        _enrich_from_mongodb,
        _fallback_search,
        _run_react_agent,
        _sanitize_text,
        build_search_history_context,
        extract_requested_type,
    )
    from src.services.search_session_service import (
        create_session,
        get_session,
        update_session_after_search,
    )

    async def _stream() -> AsyncIterator[str]:
        yield f"event: start\ndata: {json.dumps({'status': 'searching'})}\n\n"
        yield f"event: chunk\ndata: {json.dumps({'text': '正在为您智能搜索相关资源...'})}\n\n"

        # ── Session management (graceful degradation on failure) ──
        teacher_id = current_user.user_id or ""
        session = None
        try:
            if query.new_session or not query.session_id:
                session = await create_session(teacher_id, query.course_id or "")
            else:
                session = await get_session(teacher_id, query.session_id)
                if not session:
                    session = await create_session(teacher_id, query.course_id or "")
        except Exception:
            logger.warning("Session init failed, degrading to stateless search", exc_info=True)
            session = None

        # ── Build search history context ──
        history_ctx = build_search_history_context(session)

        requested_type = extract_requested_type(query.q or "")
        try:
            # Run ReAct Agent with timeout
            resources = await asyncio.wait_for(
                _run_react_agent(
                    query=query.q or "",
                    course_id=query.course_id or "",
                    matched_topic_ids=[],
                    teacher_topics=[],
                    requested_resource_type=requested_type or "",
                    excluded_resource_ids=session.excluded_resource_ids if session else [],
                    search_history_context=history_ctx["search_history_context"],
                    turn_count=history_ctx["turn_count"],
                    topic_focus=history_ctx["topic_focus"],
                ),
                timeout=120,
            )
        except asyncio.TimeoutError:
            logger.warning("ReAct Agent timed out after 120s, falling back to RAG")
            resources = await _fallback_search(
                query.q or "", query.course_id or "", top_k=query.limit or 10,
            )
        except Exception:
            logger.exception("ReAct Agent failed, falling back to RAG")
            resources = await _fallback_search(
                query.q or "", query.course_id or "", top_k=query.limit or 10,
            )

        # Enrich from MongoDB
        await _enrich_from_mongodb(resources)

        # Normalize results
        limit = query.limit or 10
        items = []
        for r in resources[:limit]:
            if not r.get("title") and not r.get("url"):
                continue
            score = r.get("relevance_score") or r.get("score", 0.0)
            raw_desc = (
                r.get("description") or r.get("content") or r.get("text", "")
            )[:300]
            sanitized_desc = _sanitize_text(raw_desc)
            items.append({
                "resource_id": r.get("resource_id") or r.get("url", ""),
                "title": r.get("title", ""),
                "description": sanitized_desc or raw_desc,
                "resource_type": r.get("resource_type", "document"),
                "relevance_score": round(float(score), 3),
                "source_url": r.get("source_url") or r.get("url", ""),
                "origin": r.get("origin", "local"),
                "match_reason": _sanitize_text(r.get("match_reason", "")),
            })

        # ── Update session after search ──
        if session:
            try:
                local_ids = [
                    r["resource_id"] for r in items
                    if r.get("origin") != "web_search" and r.get("resource_id")
                ]
                web_res = [
                    {
                        "title": r.get("title", ""),
                        "url": r.get("source_url", ""),
                        "description": r.get("description", ""),
                        "resource_type": r.get("resource_type", ""),
                    }
                    for r in items if r.get("origin") == "web_search"
                ]
                await update_session_after_search(
                    teacher_id=teacher_id,
                    session_id=session.session_id,
                    query=query.q or "",
                    recommended_ids=local_ids,
                    resource_type=requested_type,
                    topic_focus=query.q or "",
                    web_resources=web_res,
                )
            except Exception:
                logger.warning("Failed to update session after search", exc_info=True)

        # Send resource list with session info
        result_data: dict = {"items": items}
        if session:
            result_data["session_id"] = session.session_id
            result_data["turn_count"] = session.turn_count + 1
        yield f"event: results\ndata: {json.dumps(result_data, ensure_ascii=False)}\n\n"

        summary = f"为您找到 {len(items)} 条相关资源。" if items else "未找到相关资源，请尝试其他关键词。"
        yield f"event: done\ndata: {json.dumps({'text': summary, 'total': len(items)})}\n\n"

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
