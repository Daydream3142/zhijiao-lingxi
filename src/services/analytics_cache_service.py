"""Centralized analytics feedback cache service (Redis).

Provides DRY read/write/invalidate for the ``feedback:{course_id}`` key
used by Analytics (write), Teaching Design (read), Question (read), and
Grading (invalidate) agents.

Keys are structured as:
- ``feedback:{course_id}`` — course-level (always written, backward compat)
- ``feedback:{course_id}:{class_id}`` — class-level (written when class_id provided)
"""

from __future__ import annotations

from src.db.redis_client import get_redis, redis_delete, redis_get_json, redis_set_json
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Cache TTL: 7 days (same as original inline code)
_FEEDBACK_TTL = 86400 * 7


def _key(course_id: str, class_id: str = "") -> str:
    """Build the Redis key for analytics feedback."""
    if class_id:
        return f"feedback:{course_id}:{class_id}"
    return f"feedback:{course_id}"


async def get_latest_analytics(
    course_id: str, *, class_id: str = "",
) -> dict | None:
    """Retrieve the latest analytics feedback for a course/class.

    When ``class_id`` is provided, tries the class-level key first,
    then falls back to the course-level key.

    Returns the cached dict (with ``weak_points`` and ``suggestions``),
    or ``None`` if no cache exists.
    """
    if not course_id:
        return None
    try:
        if class_id:
            result = await redis_get_json(_key(course_id, class_id))
            if result is not None:
                return result
        # Fallback to course-level key
        return await redis_get_json(_key(course_id))
    except Exception:
        logger.debug("Failed to read analytics feedback for course %s", course_id)
        return None


async def save_analytics_feedback(
    course_id: str,
    weak_points: list[dict],
    suggestions: dict,
    *,
    class_id: str = "",
) -> None:
    """Persist analytics feedback to Redis for downstream agents.

    Writes both class-level and course-level keys when ``class_id`` is provided,
    so downstream agents can read either granularity.
    """
    if not course_id:
        return
    feedback = {
        "course_id": course_id,
        "weak_points": weak_points,
        "suggestions": suggestions,
    }
    try:
        # Always write course-level key (backward compat, latest wins)
        await redis_set_json(_key(course_id), feedback, ttl=_FEEDBACK_TTL)
        # Write class-level key if class_id provided
        if class_id:
            class_feedback = {**feedback, "class_id": class_id}
            await redis_set_json(
                _key(course_id, class_id), class_feedback, ttl=_FEEDBACK_TTL,
            )
            logger.info(
                "Saved analytics feedback for course %s, class %s",
                course_id, class_id,
            )
        else:
            logger.info("Saved analytics feedback for course %s", course_id)
    except Exception:
        logger.exception("Failed to save analytics feedback to Redis")


async def invalidate_analytics_cache(course_id: str) -> None:
    """Delete analytics feedback caches for a course (all class-level + course-level).

    Called after grading completes so downstream agents fetch fresh data.
    """
    if not course_id:
        return
    try:
        r = get_redis()
        # Delete course-level key
        await r.delete(_key(course_id))
        # Delete all class-level keys via SCAN (safe, non-blocking)
        keys_to_delete: list[str] = []
        async for key in r.scan_iter(match=f"feedback:{course_id}:*", count=100):
            keys_to_delete.append(key)
        if keys_to_delete:
            await r.delete(*keys_to_delete)
            logger.info(
                "Invalidated %d class-level analytics caches for course %s",
                len(keys_to_delete), course_id,
            )
        else:
            logger.info("Invalidated analytics feedback cache for course %s", course_id)
    except Exception:
        logger.debug(
            "Failed to invalidate analytics feedback cache for course %s", course_id,
        )
