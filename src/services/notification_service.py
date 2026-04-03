"""Notification service: CRUD operations for teacher notifications."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from src.db.mongodb import get_mongo_db
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def create_notification(
    teacher_id: str,
    type_: str,
    title: str,
    message: str,
    related_id: Optional[str] = None,
    related_type: Optional[str] = None,
) -> str:
    """Create a new notification.

    Args:
        teacher_id: Target teacher.
        type_: Notification type (system/agent/schedule/exam).
        title: Notification title.
        message: Notification body.
        related_id: Optional related entity ID.
        related_type: Optional related entity type.

    Returns:
        The notification_id.
    """
    db = get_mongo_db()
    notification_id = uuid.uuid4().hex[:16]
    doc = {
        "notification_id": notification_id,
        "teacher_id": teacher_id,
        "type": type_,
        "title": title,
        "message": message,
        "is_read": False,
        "created_at": datetime.now(timezone.utc),
        "related_id": related_id,
        "related_type": related_type,
    }
    await db["notifications"].insert_one(doc)
    return notification_id


async def get_notifications(
    teacher_id: str, limit: int = 10, unread_only: bool = False,
) -> list[dict]:
    """Get notifications for a teacher.

    Args:
        teacher_id: Teacher ID.
        limit: Max number of notifications.
        unread_only: If True, return only unread notifications.

    Returns:
        List of notification dicts.
    """
    db = get_mongo_db()
    query: dict = {"teacher_id": teacher_id}
    if unread_only:
        query["is_read"] = False
    cursor = db["notifications"].find(
        query, {"_id": 0}
    ).sort("created_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def mark_as_read(notification_id: str, teacher_id: str) -> bool:
    """Mark a single notification as read.

    Args:
        notification_id: Notification ID.
        teacher_id: Teacher ID for ownership check.

    Returns:
        True if updated.
    """
    db = get_mongo_db()
    result = await db["notifications"].update_one(
        {"notification_id": notification_id, "teacher_id": teacher_id},
        {"$set": {"is_read": True}},
    )
    return result.modified_count > 0


async def mark_all_as_read(teacher_id: str) -> int:
    """Mark all notifications as read for a teacher.

    Args:
        teacher_id: Teacher ID.

    Returns:
        Number of notifications updated.
    """
    db = get_mongo_db()
    result = await db["notifications"].update_many(
        {"teacher_id": teacher_id, "is_read": False},
        {"$set": {"is_read": True}},
    )
    return result.modified_count


async def get_unread_count(teacher_id: str) -> int:
    """Get unread notification count for a teacher.

    Args:
        teacher_id: Teacher ID.

    Returns:
        Number of unread notifications.
    """
    db = get_mongo_db()
    return await db["notifications"].count_documents(
        {"teacher_id": teacher_id, "is_read": False}
    )
