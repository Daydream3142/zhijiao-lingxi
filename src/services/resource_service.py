"""Resource service: favorites and category management via MongoDB."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.db.mongodb import get_mongo_db


_FAVORITES_COL = "resource_favorites"
_RESOURCES_COL = "resource_contents"


async def get_user_favorites(user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Get a user's favorited resources.

    Args:
        user_id: The user's ID.
        limit: Max number of favorites to return.

    Returns:
        List of favorite resource dicts.
    """
    db = get_mongo_db()
    cursor = db[_FAVORITES_COL].find(
        {"user_id": user_id},
        {"_id": 0},
    ).sort("created_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def toggle_favorite(user_id: str, resource_id: str) -> dict[str, Any]:
    """Toggle a resource favorite for the user.

    If the resource is already favorited, remove it. Otherwise, add it.

    Args:
        user_id: The user's ID.
        resource_id: The resource ID to toggle.

    Returns:
        Dict with 'favorited' bool and 'resource_id'.
    """
    db = get_mongo_db()
    col = db[_FAVORITES_COL]

    existing = await col.find_one({"user_id": user_id, "resource_id": resource_id})

    if existing:
        await col.delete_one({"user_id": user_id, "resource_id": resource_id})
        return {"favorited": False, "resource_id": resource_id}

    # Fetch resource title for display
    resource = await db[_RESOURCES_COL].find_one(
        {"resource_id": resource_id},
        {"_id": 0, "title": 1, "resource_type": 1},
    )

    await col.insert_one({
        "user_id": user_id,
        "resource_id": resource_id,
        "title": resource.get("title", "") if resource else "",
        "resource_type": resource.get("resource_type", "") if resource else "",
        "created_at": datetime.now(timezone.utc),
    })
    return {"favorited": True, "resource_id": resource_id}


async def get_resource_categories() -> list[dict[str, Any]]:
    """Get resource categories with counts.

    Returns:
        List of category dicts with id, name, count.
    """
    db = get_mongo_db()
    pipeline = [
        {"$group": {"_id": "$resource_type", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    results = await db[_RESOURCES_COL].aggregate(pipeline).to_list(length=100)

    type_labels = {
        "text": "文本资料",
        "image": "图片素材",
        "video": "视频资源",
        "audio": "音频资源",
        "ppt": "PPT课件",
        "document": "文档资料",
    }

    categories = []
    for r in results:
        type_id = r["_id"] or "other"
        categories.append({
            "category_id": type_id,
            "name": type_labels.get(type_id, type_id),
            "count": r["count"],
        })
    return categories
