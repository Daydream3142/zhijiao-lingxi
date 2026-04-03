"""Utility for writing operation logs to MongoDB."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from src.db.mongodb import get_mongo_db
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def log_operation(user_id: str, operation: str, details: str = "") -> None:
    """Write an operation log entry to MongoDB.

    Args:
        user_id: The user performing the operation.
        operation: Short description of the operation.
        details: Optional detailed information.
    """
    try:
        db = get_mongo_db()
        await db["operation_logs"].insert_one({
            "log_id": uuid.uuid4().hex[:16],
            "user_id": user_id,
            "operation_time": datetime.now(timezone.utc),
            "operation": operation,
            "details": details,
        })
    except Exception:
        logger.warning("Failed to write operation log: %s", operation)
