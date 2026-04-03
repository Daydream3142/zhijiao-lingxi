"""Search session management via Redis for AI search multi-turn context."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from src.db.redis_client import get_redis
from src.models.resource import SearchSession
from src.utils.logger import get_logger

logger = get_logger(__name__)

SESSION_TTL = 86400  # 24 hours
SESSION_KEY_PREFIX = "search_session"
MAX_HISTORY_TURNS = 10
MAX_EXCLUDED_IDS = 50


def _build_key(teacher_id: str, session_id: str) -> str:
    """Build Redis key for search session."""
    return f"{SESSION_KEY_PREFIX}:{teacher_id}:{session_id}"


async def create_session(teacher_id: str, course_id: str = "") -> SearchSession:
    """Create a new search session.

    Args:
        teacher_id: Teacher's unique ID.
        course_id: Optional course ID for context.

    Returns:
        Newly created SearchSession.
    """
    session = SearchSession(
        session_id=uuid.uuid4().hex[:12],
        teacher_id=teacher_id,
        course_id=course_id,
    )
    try:
        redis = get_redis()
        key = _build_key(teacher_id, session.session_id)
        await redis.setex(key, SESSION_TTL, session.model_dump_json())
    except Exception:
        logger.warning("Failed to save new session to Redis", exc_info=True)
    return session


async def get_session(teacher_id: str, session_id: str) -> SearchSession | None:
    """Retrieve an existing session.

    Args:
        teacher_id: Teacher's unique ID.
        session_id: Session ID to retrieve.

    Returns:
        SearchSession if found and not expired, None otherwise.
    """
    try:
        redis = get_redis()
        key = _build_key(teacher_id, session_id)
        data = await redis.get(key)
        if not data:
            return None
        await redis.expire(key, SESSION_TTL)
        return SearchSession.model_validate_json(data)
    except Exception:
        logger.warning("Failed to get session from Redis", exc_info=True)
        return None


async def update_session_after_search(
    teacher_id: str,
    session_id: str,
    query: str,
    recommended_ids: list[str],
    resource_type: str | None = None,
    topic_focus: str = "",
    web_resources: list[dict] | None = None,
) -> None:
    """Update session context after a search completes.

    Args:
        teacher_id: Teacher's unique ID.
        session_id: Session ID to update.
        query: The query used in this search turn.
        recommended_ids: Local resource IDs recommended in this turn.
        resource_type: Requested resource type (if any).
        topic_focus: Extracted topic focus from query.
        web_resources: Web resource summaries (title, url, description, resource_type).
    """
    try:
        session = await get_session(teacher_id, session_id)
        if not session:
            logger.warning("Session %s not found for update, skipping", session_id)
            return

        session.previous_queries.append(query)
        session.excluded_resource_ids.extend(recommended_ids)
        # Also exclude web resource URLs to avoid re-recommending
        if web_resources:
            session.excluded_resource_ids.extend(
                [wr["url"] for wr in web_resources if wr.get("url")]
            )
        session.recommended_history.append({
            "query": query,
            "resource_ids": recommended_ids,
            "web_resources": web_resources or [],
            "resource_type": resource_type,
        })
        session.turn_count += 1
        session.last_active = datetime.now(timezone.utc)

        if topic_focus:
            session.topic_focus = topic_focus

        # Prevent unbounded list growth
        if len(session.previous_queries) > MAX_HISTORY_TURNS:
            session.previous_queries = session.previous_queries[-MAX_HISTORY_TURNS:]
        if len(session.excluded_resource_ids) > MAX_EXCLUDED_IDS:
            session.excluded_resource_ids = session.excluded_resource_ids[-MAX_EXCLUDED_IDS:]
        if len(session.recommended_history) > MAX_HISTORY_TURNS:
            session.recommended_history = session.recommended_history[-MAX_HISTORY_TURNS:]

        redis = get_redis()
        key = _build_key(teacher_id, session.session_id)
        await redis.setex(key, SESSION_TTL, session.model_dump_json())
    except Exception:
        logger.warning("Failed to update session in Redis", exc_info=True)


async def delete_session(teacher_id: str, session_id: str) -> None:
    """Delete a search session.

    Args:
        teacher_id: Teacher's unique ID.
        session_id: Session ID to delete.
    """
    try:
        redis = get_redis()
        key = _build_key(teacher_id, session_id)
        await redis.delete(key)
    except Exception:
        logger.warning("Failed to delete session from Redis", exc_info=True)


async def list_sessions(teacher_id: str) -> list[SearchSession]:
    """List all active search sessions for a teacher.

    Args:
        teacher_id: Teacher's unique ID.

    Returns:
        List of SearchSession sorted by last_active descending.
    """
    try:
        redis = get_redis()
        pattern = f"{SESSION_KEY_PREFIX}:{teacher_id}:*"
        keys: list[str] = []
        async for key in redis.scan_iter(match=pattern):
            keys.append(key)
        sessions: list[SearchSession] = []
        for key in keys:
            data = await redis.get(key)
            if data:
                sessions.append(SearchSession.model_validate_json(data))
        sessions.sort(key=lambda s: s.last_active, reverse=True)
        return sessions
    except Exception:
        logger.warning("Failed to list sessions from Redis", exc_info=True)
        return []
