"""Memory service: three-layer memory (Redis short-term, MongoDB long-term, ChromaDB semantic)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from src.db.chroma import DIALOGUE_SUMMARIES, get_collection
from src.db.mongodb import MongoRepository
from src.db.redis_client import redis_delete, redis_get_json, redis_set_json
from src.models.user import TeacherProfile
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Dialogue compression constants ────────────────────────────

COMPRESS_THRESHOLD = 25
KEEP_RECENT = 8

# ── Repositories ──────────────────────────────────────────────

_teacher_profile_repo = MongoRepository("teacher_profiles")
_dialogue_history_repo = MongoRepository("dialogue_history")

# ── Redis key patterns & TTLs ─────────────────────────────────

_DIALOGUE_TTL = 86400  # 24 h
_PROFILE_CACHE_TTL = 7200  # 2 h
_SESSION_LIST_TTL = 604800  # 7 days


def _dialogue_key(teacher_id: str, session_id: str) -> str:
    return f"dialogue:{teacher_id}:{session_id}"


def _profile_cache_key(teacher_id: str) -> str:
    return f"cache:profile:{teacher_id}"


# ── Teacher Profile (MongoDB + Redis cache) ───────────────────


async def load_teacher_profile(teacher_id: str) -> dict[str, Any] | None:
    """Load teacher profile from Redis cache, falling back to MongoDB.

    Returns the raw profile dict (preferences, history stats, etc.)
    that gets merged into TeacherProfile.preferences by the caller.
    """
    cache_key = _profile_cache_key(teacher_id)

    # Try cache first
    cached = await redis_get_json(cache_key)
    if cached is not None:
        logger.debug("Redis cache HIT for teacher profile %s", teacher_id)
        return cached

    logger.debug("Redis cache MISS for teacher profile %s, loading from MongoDB", teacher_id)

    # Fallback to MongoDB
    doc = await _teacher_profile_repo.find_one({"teacher_id": teacher_id})
    if doc is None:
        return None

    # Remove Mongo _id for JSON-serialisability
    doc.pop("_id", None)

    # Cache for next time
    await redis_set_json(cache_key, doc, ttl=_PROFILE_CACHE_TTL)
    return doc


async def update_teacher_profile(teacher_id: str, updates: dict[str, Any]) -> None:
    """Incrementally update teacher profile in MongoDB and invalidate cache.

    *updates* is a partial dict merged into the existing document via $set.
    """
    updates["updated_at"] = datetime.now(timezone.utc)
    await _teacher_profile_repo.update_one(
        {"teacher_id": teacher_id},
        {"$set": updates},
        upsert=True,
    )

    # Invalidate Redis cache so next load picks up fresh data
    await redis_delete(_profile_cache_key(teacher_id))
    logger.info("Updated teacher profile for %s", teacher_id)


# ── Dialogue Summary (ChromaDB semantic + MongoDB raw) ────────


async def load_memory_context(teacher_id: str, topic: str, *, top_k: int = 3) -> str:
    """Retrieve relevant historical dialogue summaries from ChromaDB.

    Returns a concatenated string of the top-k most relevant summaries
    that the Agent can inject into its system prompt.
    """
    collection = get_collection(DIALOGUE_SUMMARIES)

    results = collection.query(
        query_texts=[topic],
        n_results=top_k,
        where={"teacher_id": teacher_id},
    )

    documents = results.get("documents", [[]])[0]
    if not documents:
        return ""

    # Join summaries with separator
    return "\n---\n".join(documents)


async def save_dialogue_summary(
    teacher_id: str,
    session_id: str,
    summary: str,
    *,
    topic: str = "",
) -> None:
    """Persist a dialogue summary to both MongoDB and ChromaDB.

    MongoDB stores the full dialogue record; ChromaDB stores the summary
    text with metadata for semantic retrieval.
    """
    now = datetime.now(timezone.utc)
    doc_id = uuid.uuid4().hex

    # 1. MongoDB — structured long-term storage
    await _dialogue_history_repo.update_one(
        {"teacher_id": teacher_id, "session_id": session_id},
        {
            "$set": {
                "summary": summary,
                "topic": topic,
                "updated_at": now,
            },
            "$setOnInsert": {
                "dialogue_id": doc_id,
                "teacher_id": teacher_id,
                "session_id": session_id,
                "timestamp": now,
                "messages": [],
                "modification_traces": [],
            },
        },
        upsert=True,
    )

    # 2. ChromaDB — semantic vector storage
    collection = get_collection(DIALOGUE_SUMMARIES)
    chroma_id = f"{teacher_id}:{session_id}"
    collection.upsert(
        ids=[chroma_id],
        documents=[summary],
        metadatas=[
            {
                "teacher_id": teacher_id,
                "session_id": session_id,
                "topic": topic,
                "summary_time": now.isoformat(),
            }
        ],
    )

    logger.info("Saved dialogue summary for teacher=%s session=%s", teacher_id, session_id)


# ── Short-term Dialogue Messages (Redis) ─────────────────────


async def save_dialogue_messages(
    teacher_id: str,
    session_id: str,
    messages: list[dict[str, str]],
) -> None:
    """Store the current dialogue message list in Redis (short-term)."""
    key = _dialogue_key(teacher_id, session_id)
    await redis_set_json(key, {"messages": messages}, ttl=_DIALOGUE_TTL)


async def load_dialogue_messages(
    teacher_id: str,
    session_id: str,
) -> list[dict[str, str]]:
    """Load current dialogue messages from Redis. Returns [] if expired/missing."""
    key = _dialogue_key(teacher_id, session_id)
    data = await redis_get_json(key)
    if data is None:
        return []
    return data.get("messages", [])


async def clear_dialogue_messages(teacher_id: str, session_id: str) -> None:
    """Remove short-term dialogue from Redis."""
    await redis_delete(_dialogue_key(teacher_id, session_id))


# ── Chat Session List (Redis) ───────────────────────────────


def _session_list_key(teacher_id: str, course_id: str, scope: str = "") -> str:
    if scope:
        return f"chat_sessions:{teacher_id}:{course_id}:{scope}"
    return f"chat_sessions:{teacher_id}:{course_id}"


async def list_chat_sessions(
    teacher_id: str, course_id: str, *, scope: str = "",
) -> list[dict[str, Any]]:
    """List all chat sessions for a teacher+course pair."""
    key = _session_list_key(teacher_id, course_id, scope)
    data = await redis_get_json(key)
    if data is None:
        return []
    return data.get("sessions", [])


async def create_chat_session(
    teacher_id: str,
    course_id: str,
    session_id: str,
    title: str = "新对话",
    *,
    scope: str = "",
) -> dict[str, Any]:
    """Create a new chat session and append to the session list."""
    key = _session_list_key(teacher_id, course_id, scope)
    data = await redis_get_json(key) or {"sessions": []}
    session_info: dict[str, Any] = {
        "session_id": session_id,
        "title": title,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    data["sessions"].append(session_info)
    await redis_set_json(key, data, ttl=_SESSION_LIST_TTL)
    return session_info


async def delete_chat_session(
    teacher_id: str,
    course_id: str,
    session_id: str,
    *,
    scope: str = "",
) -> None:
    """Delete a chat session from the list and clear its messages."""
    key = _session_list_key(teacher_id, course_id, scope)
    data = await redis_get_json(key)
    if data:
        data["sessions"] = [
            s for s in data.get("sessions", []) if s["session_id"] != session_id
        ]
        await redis_set_json(key, data, ttl=_SESSION_LIST_TTL)
    await clear_dialogue_messages(teacher_id, session_id)


async def compress_dialogue_if_needed(teacher_id: str, session_id: str) -> bool:
    """Compress old dialogue messages into a summary if threshold exceeded.

    Keeps the most recent KEEP_RECENT messages and replaces older ones
    with a system-level summary generated by LLM.

    Returns True if compression was performed.
    """
    messages = await load_dialogue_messages(teacher_id, session_id)
    if not messages or len(messages) <= COMPRESS_THRESHOLD:
        return False

    history = messages[:-KEEP_RECENT]
    recent = messages[-KEEP_RECENT:]

    from src.agents.llm import get_llm  # lazy import to avoid circular dependency

    llm = get_llm(task_type="rewrite")
    history_text = "\n".join(
        f"{'教师' if m.get('role') == 'user' else 'AI'}: {m.get('content', '')[:200]}"
        for m in history
    )
    prompt = f"请将以下对话历史压缩为简洁摘要（不超过200字），保留关键信息：\n\n{history_text[:3000]}\n\n摘要："
    result = await llm.ainvoke(prompt)
    summary = result.content.strip()

    compressed = [{"role": "system", "content": f"[历史对话摘要] {summary}"}, *recent]
    await save_dialogue_messages(teacher_id, session_id, compressed)
    await save_dialogue_summary(teacher_id, session_id, summary, topic="dialogue_compression")

    logger.info("Dialogue compressed: %d -> %d messages", len(messages), len(compressed))
    return True


async def update_chat_session_title(
    teacher_id: str,
    course_id: str,
    session_id: str,
    title: str,
    *,
    scope: str = "",
) -> None:
    """Update the title of a chat session."""
    key = _session_list_key(teacher_id, course_id, scope)
    data = await redis_get_json(key)
    if data is None:
        return
    for s in data.get("sessions", []):
        if s["session_id"] == session_id:
            s["title"] = title
            break
    await redis_set_json(key, data, ttl=_SESSION_LIST_TTL)
