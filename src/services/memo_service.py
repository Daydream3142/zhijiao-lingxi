"""Memo service: CRUD operations for teacher memos/reminders."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from src.db.mongodb import get_mongo_db
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def create_memo(teacher_id: str, data: dict[str, Any]) -> str:
    """Create a new memo.

    Args:
        teacher_id: Teacher ID.
        data: Memo fields (title, description, due_date, priority, etc.).

    Returns:
        The memo_id.
    """
    db = get_mongo_db()
    memo_id = uuid.uuid4().hex[:16]
    now = datetime.now(timezone.utc)
    doc = {
        "memo_id": memo_id,
        "teacher_id": teacher_id,
        "title": data.get("title", ""),
        "description": data.get("description", ""),
        "due_date": data.get("due_date"),
        "priority": data.get("priority", "medium"),
        "progress": data.get("progress", 0),
        "related_course_id": data.get("related_course_id"),
        "status": data.get("status", "active"),
        "created_at": now,
        "updated_at": now,
    }
    await db["teacher_memos"].insert_one(doc)
    return memo_id


async def get_memos(
    teacher_id: str, status: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Get memos for a teacher.

    Args:
        teacher_id: Teacher ID.
        status: Optional filter by status (active/completed/archived).

    Returns:
        List of memo dicts.
    """
    db = get_mongo_db()
    query: dict[str, Any] = {"teacher_id": teacher_id}
    if status:
        query["status"] = status
    cursor = db["teacher_memos"].find(
        query, {"_id": 0}
    ).sort("created_at", -1)
    return await cursor.to_list(length=100)


async def update_memo(memo_id: str, updates: dict[str, Any], teacher_id: str) -> bool:
    """Update a memo.

    Args:
        memo_id: Memo ID.
        updates: Fields to update.
        teacher_id: Teacher ID for ownership check.

    Returns:
        True if updated.
    """
    db = get_mongo_db()
    updates["updated_at"] = datetime.now(timezone.utc)
    result = await db["teacher_memos"].update_one(
        {"memo_id": memo_id, "teacher_id": teacher_id},
        {"$set": updates},
    )
    return result.modified_count > 0


async def delete_memo(memo_id: str, teacher_id: str) -> bool:
    """Delete a memo.

    Args:
        memo_id: Memo ID.
        teacher_id: Teacher ID for ownership check.

    Returns:
        True if deleted.
    """
    db = get_mongo_db()
    result = await db["teacher_memos"].delete_one(
        {"memo_id": memo_id, "teacher_id": teacher_id},
    )
    return result.deleted_count > 0
