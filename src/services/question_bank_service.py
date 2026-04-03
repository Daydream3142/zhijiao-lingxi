"""Question Bank service: CRUD for MongoDB + ChromaDB dual-write, and Redis draft management."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from src.db.chroma import QUESTION_BANK, get_collection, get_embedding_fn
from src.db.mongodb import get_mongo_db
from src.db.redis_client import get_redis, redis_delete, redis_get_json, redis_set_json
from src.models.question import QuestionBankEntry
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Question Bank CRUD ───────────────────────────────────────────


async def save_to_bank(entry: QuestionBankEntry) -> str:
    """Save a single question to the bank (MongoDB + ChromaDB).

    Args:
        entry: QuestionBankEntry to persist.

    Returns:
        The question_id of the saved entry.
    """
    db = get_mongo_db()
    doc = entry.model_dump(mode="json")
    doc["created_at"] = datetime.now(timezone.utc).isoformat()

    await db["question_bank"].update_one(
        {"question_id": entry.question_id, "course_id": entry.course_id},
        {"$set": doc},
        upsert=True,
    )

    # Write to ChromaDB for similarity search
    try:
        collection = get_collection(QUESTION_BANK)
        collection.upsert(
            ids=[entry.question_id],
            documents=[entry.question.stem],
            metadatas=[{
                "course_id": entry.course_id,
                "question_type": entry.question.type.value if hasattr(entry.question.type, "value") else str(entry.question.type),
                "difficulty": entry.question.difficulty.value if hasattr(entry.question.difficulty, "value") else str(entry.question.difficulty),
                "knowledge_point_id": entry.question.knowledge_point_id,
                "quality_score": entry.quality_score,
            }],
        )
    except Exception:
        logger.error("Failed to write question %s to ChromaDB (eventual consistency)", entry.question_id, exc_info=True)

    return entry.question_id


async def batch_save_to_bank(entries: list[QuestionBankEntry]) -> int:
    """Batch save questions to the bank.

    Args:
        entries: List of QuestionBankEntry items.

    Returns:
        Number of successfully saved entries.
    """
    if not entries:
        return 0

    db = get_mongo_db()
    now = datetime.now(timezone.utc).isoformat()
    saved = 0

    for entry in entries:
        try:
            doc = entry.model_dump(mode="json")
            doc["created_at"] = now
            await db["question_bank"].update_one(
                {"question_id": entry.question_id, "course_id": entry.course_id},
                {"$set": doc},
                upsert=True,
            )
            saved += 1
        except Exception:
            logger.error("Failed to save question %s to MongoDB", entry.question_id, exc_info=True)

    # Batch write to ChromaDB
    try:
        collection = get_collection(QUESTION_BANK)
        ids = [e.question_id for e in entries]
        documents = [e.question.stem for e in entries]
        metadatas = [
            {
                "course_id": e.course_id,
                "question_type": e.question.type.value if hasattr(e.question.type, "value") else str(e.question.type),
                "difficulty": e.question.difficulty.value if hasattr(e.question.difficulty, "value") else str(e.question.difficulty),
                "knowledge_point_id": e.question.knowledge_point_id,
                "quality_score": e.quality_score,
            }
            for e in entries
        ]
        collection.upsert(ids=ids, documents=documents, metadatas=metadatas)
    except Exception:
        logger.error("Failed to batch write %d questions to ChromaDB", len(entries), exc_info=True)

    return saved


async def query_from_bank(
    course_id: str,
    question_type: str | None = None,
    kp_id: str | None = None,
    difficulty: str | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    """Query questions from the bank with pagination.

    Returns:
        Tuple of (questions list, total count).
    """
    db = get_mongo_db()
    filter_: dict[str, Any] = {"course_id": course_id}
    if question_type:
        filter_["question.type"] = question_type
    if kp_id:
        filter_["question.knowledge_point_id"] = kp_id
    if difficulty:
        filter_["question.difficulty"] = difficulty

    total = await db["question_bank"].count_documents(filter_)
    skip = (page - 1) * size
    cursor = db["question_bank"].find(
        filter_, {"_id": 0},
    ).sort("created_at", -1).skip(skip).limit(size)
    items = await cursor.to_list(length=size)

    # Flatten nested question sub-object to top level for frontend consumption
    for item in items:
        q = item.pop("question", {})
        item.update(q)

    return items, total


async def delete_from_bank(question_id: str, course_id: str) -> bool:
    """Delete a question from both MongoDB and ChromaDB.

    Args:
        question_id: The question ID.
        course_id: The course ID.

    Returns:
        True if the MongoDB document was deleted.
    """
    db = get_mongo_db()
    result = await db["question_bank"].delete_one(
        {"question_id": question_id, "course_id": course_id},
    )

    try:
        collection = get_collection(QUESTION_BANK)
        collection.delete(ids=[question_id])
    except Exception:
        logger.error("Failed to delete question %s from ChromaDB", question_id, exc_info=True)

    return result.deleted_count > 0


async def update_quality_score(question_id: str, **kwargs: Any) -> None:
    """Update quality-related fields for a question bank entry.

    Args:
        question_id: The question ID.
        **kwargs: Fields to update (e.g. quality_score, usage_count, avg_correct_rate).
    """
    if not kwargs:
        return
    db = get_mongo_db()
    await db["question_bank"].update_one(
        {"question_id": question_id},
        {"$set": kwargs},
    )


async def retrieve_from_bank_for_exam(
    course_id: str,
    outline: list[dict[str, Any]],
    max_per_point: int = 2,
) -> list[dict[str, Any]]:
    """Retrieve matching questions from the bank for an outline.

    Args:
        course_id: Course ID.
        outline: List of QuestionOutlineItem dicts.
        max_per_point: Max questions per knowledge point to reuse.

    Returns:
        List of matching Question dicts from the bank.
    """
    db = get_mongo_db()
    matched: list[dict[str, Any]] = []

    for item in outline:
        kp_id = item.get("knowledge_point_id", "")
        q_type = item.get("question_type", "")
        difficulty = item.get("difficulty", "")

        filter_: dict[str, Any] = {
            "course_id": course_id,
            "question.knowledge_point_id": kp_id,
            "question.type": q_type,
        }
        if difficulty:
            filter_["question.difficulty"] = difficulty

        cursor = db["question_bank"].find(
            filter_, {"_id": 0},
        ).sort("quality_score", -1).limit(max_per_point)
        items = await cursor.to_list(length=max_per_point)
        matched.extend(items)

    return matched


async def get_bank_stats(course_id: str) -> dict[str, Any]:
    """Get aggregated statistics for the question bank.

    Args:
        course_id: Course ID.

    Returns:
        Statistics dict.
    """
    from src.agents.tools.question_tools import get_question_bank_stats
    return await get_question_bank_stats(course_id)


async def ensure_indexes() -> None:
    """Create MongoDB indexes for the question_bank collection."""
    db = get_mongo_db()
    col = db["question_bank"]
    await col.create_index([("question_id", 1), ("course_id", 1)], unique=True)
    await col.create_index([("course_id", 1), ("question.type", 1)])
    await col.create_index([("course_id", 1), ("question.knowledge_point_id", 1)])
    await col.create_index([("course_id", 1), ("quality_score", -1)])
    await col.create_index("created_at")
    logger.info("Question bank MongoDB indexes ensured")


# ── Redis Draft Management ───────────────────────────────────────

DRAFT_KEY_PREFIX = "question_draft"
DRAFT_TTL = 3600  # 1 hour


def _draft_key(teacher_id: str, draft_id: str) -> str:
    """Build the Redis key for a draft."""
    return f"{DRAFT_KEY_PREFIX}:{teacher_id}:{draft_id}"


async def save_draft(
    teacher_id: str,
    questions: list[dict[str, Any]],
    course_id: str,
    outline: list[dict[str, Any]],
) -> str:
    """Save a question draft to Redis.

    Args:
        teacher_id: Teacher ID.
        questions: List of Question dicts.
        course_id: Course ID.
        outline: List of QuestionOutlineItem dicts.

    Returns:
        The draft_id.
    """
    draft_id = uuid.uuid4().hex[:16]
    data = {
        "draft_id": draft_id,
        "teacher_id": teacher_id,
        "course_id": course_id,
        "questions": questions,
        "outline": outline,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await redis_set_json(_draft_key(teacher_id, draft_id), data, ttl=DRAFT_TTL)
    return draft_id


async def get_draft(teacher_id: str, draft_id: str) -> dict[str, Any] | None:
    """Retrieve a draft and refresh its TTL.

    Args:
        teacher_id: Teacher ID.
        draft_id: Draft ID.

    Returns:
        Draft data dict or None if not found.
    """
    key = _draft_key(teacher_id, draft_id)
    data = await redis_get_json(key)
    if data is not None:
        # Refresh TTL
        try:
            r = get_redis()
            await r.expire(key, DRAFT_TTL)
        except Exception:
            logger.debug("Failed to refresh draft TTL")
    return data


async def update_draft_question(
    teacher_id: str,
    draft_id: str,
    question_id: str,
    updated_fields: dict[str, Any],
) -> bool:
    """Update a specific question within a draft.

    Args:
        teacher_id: Teacher ID.
        draft_id: Draft ID.
        question_id: ID of the question to update.
        updated_fields: Fields to merge into the question.

    Returns:
        True if the question was found and updated.
    """
    key = _draft_key(teacher_id, draft_id)
    data = await redis_get_json(key)
    if data is None:
        return False

    questions = data.get("questions", [])
    found = False
    for q in questions:
        if q.get("question_id") == question_id:
            q.update(updated_fields)
            q["is_teacher_edited"] = True
            found = True
            break

    if found:
        data["questions"] = questions
        await redis_set_json(key, data, ttl=DRAFT_TTL)

    return found


async def delete_draft_question(
    teacher_id: str,
    draft_id: str,
    question_id: str,
) -> bool:
    """Remove a question from a draft.

    Args:
        teacher_id: Teacher ID.
        draft_id: Draft ID.
        question_id: ID of the question to remove.

    Returns:
        True if the question was found and removed.
    """
    key = _draft_key(teacher_id, draft_id)
    data = await redis_get_json(key)
    if data is None:
        return False

    questions = data.get("questions", [])
    new_questions = [q for q in questions if q.get("question_id") != question_id]

    if len(new_questions) == len(questions):
        return False

    data["questions"] = new_questions
    await redis_set_json(key, data, ttl=DRAFT_TTL)
    return True


async def add_draft_question(
    teacher_id: str,
    draft_id: str,
    question: dict[str, Any],
) -> bool:
    """Add a question to an existing draft.

    Args:
        teacher_id: Teacher ID.
        draft_id: Draft ID.
        question: Question dict to add.

    Returns:
        True if the draft was found and question added.
    """
    key = _draft_key(teacher_id, draft_id)
    data = await redis_get_json(key)
    if data is None:
        return False

    data.setdefault("questions", []).append(question)
    await redis_set_json(key, data, ttl=DRAFT_TTL)
    return True


async def delete_draft(teacher_id: str, draft_id: str) -> None:
    """Delete a draft from Redis.

    Args:
        teacher_id: Teacher ID.
        draft_id: Draft ID.
    """
    await redis_delete(_draft_key(teacher_id, draft_id))
