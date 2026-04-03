"""Teaching outline CRUD service."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Any

import jieba
from sqlalchemy import delete, select, update

from src.db.mysql import TeachingOutline, async_session_factory
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── jieba custom dictionary (loaded once per course_id) ──────────────
_jieba_initialized: dict[str, bool] = {}


def _ensure_jieba_dict(course_id: str) -> None:
    """Load domain terms from ChromaDB knowledge_topics into jieba.

    Extracts keywords and short titles from documents and registers them
    as high-frequency words so jieba can segment domain-specific terms.
    Only runs once per course_id per process lifetime.

    Args:
        course_id: Course ID to scope the term loading.
    """
    if _jieba_initialized.get(course_id):
        return
    try:
        from src.db.chroma import KNOWLEDGE_TOPICS, get_collection
        collection = get_collection(KNOWLEDGE_TOPICS)
        data = collection.get(
            where={"course_id": course_id},
            include=["metadatas", "documents"],
        )
        if not data or not data.get("ids"):
            _jieba_initialized[course_id] = True
            return

        metadatas = data.get("metadatas") or [{}] * len(data["ids"])
        docs = data.get("documents") or [""] * len(data["ids"])
        added: set[str] = set()

        for meta, doc in zip(metadatas, docs):
            # Extract keywords from document text
            if doc and "Keywords: " in doc:
                kw_part = doc.split("Keywords: ", 1)[1]
                for kw in kw_part.split(", "):
                    kw = kw.strip()
                    if 2 <= len(kw) <= 8 and kw not in added:
                        jieba.add_word(kw, freq=10000)
                        added.add(kw)
            # Also add short titles
            title = (meta or {}).get("title", "")
            if 2 <= len(title) <= 6 and title not in added:
                jieba.add_word(title, freq=10000)
                added.add(title)

        logger.debug("jieba dict loaded for course %s: %d terms", course_id, len(added))
    except Exception:
        logger.debug("Failed to load jieba dict for course %s", course_id, exc_info=True)
    _jieba_initialized[course_id] = True


async def create_outline(
    course_id: str, teacher_id: str, data: dict[str, Any],
) -> dict[str, Any]:
    """Create a new teaching outline entry.

    Args:
        course_id: Course ID.
        teacher_id: Teacher ID.
        data: Dict with lecture_number, title, description, topics_text, class_hours, sort_order.

    Returns:
        The created outline as a dict.
    """
    outline_id = uuid.uuid4().hex[:16]
    topics_text = data.get("topics_text", "")
    title = data.get("title", "")

    async with async_session_factory() as session:
        async with session.begin():
            outline = TeachingOutline(
                outline_id=outline_id,
                course_id=course_id,
                teacher_id=teacher_id,
                lecture_number=data.get("lecture_number", 1),
                title=title,
                description=data.get("description"),
                topics_text=topics_text,
                class_hours=data.get("class_hours", 2),
                sort_order=data.get("sort_order", data.get("lecture_number", 1)),
                matched_topic_ids=None,
            )
            session.add(outline)
            await session.flush()
            await session.refresh(outline)
            result = _outline_to_dict(outline, matched_ids=None)

    return result  # matched_topic_ids=null — frontend shows "匹配中" then calls rematch


async def auto_match_topics(
    course_id: str, topics_text: str, title: str = "",
) -> list[str]:
    """Match teacher-defined topics against KG topics in ChromaDB.

    Delegates to _sync_match_topics (four-way matching) via run_in_executor.

    Args:
        course_id: Course ID to scope the search.
        topics_text: Teacher's topic description text.
        title: Lecture title for additional context.

    Returns:
        List of matched topic IDs from four-way matching.
    """
    if not topics_text and not title:
        return []

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None, _sync_match_topics, course_id, topics_text, title,
    )


async def get_outlines(
    course_id: str, teacher_id: str,
) -> list[dict[str, Any]]:
    """Get all outlines for a course, ordered by sort_order and lecture_number."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(TeachingOutline)
            .where(
                TeachingOutline.course_id == course_id,
                TeachingOutline.teacher_id == teacher_id,
            )
            .order_by(TeachingOutline.sort_order, TeachingOutline.lecture_number)
        )
        rows = result.scalars().all()

    return [_outline_to_dict(row) for row in rows]


async def get_outline_by_id(
    outline_id: str, teacher_id: str,
) -> dict[str, Any] | None:
    """Get a single outline by ID."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(TeachingOutline).where(
                TeachingOutline.outline_id == outline_id,
                TeachingOutline.teacher_id == teacher_id,
            )
        )
        row = result.scalar_one_or_none()

    return _outline_to_dict(row) if row else None


async def update_outline(
    outline_id: str, teacher_id: str, updates: dict[str, Any],
) -> dict[str, Any] | None:
    """Update an outline. Re-matches topics if topics_text changed."""
    async with async_session_factory() as session:
        async with session.begin():
            result = await session.execute(
                select(TeachingOutline).where(
                    TeachingOutline.outline_id == outline_id,
                    TeachingOutline.teacher_id == teacher_id,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return None

            for field in ("lecture_number", "title", "description", "topics_text", "class_hours", "sort_order"):
                if field in updates:
                    setattr(row, field, updates[field])

            needs_rematch = "topics_text" in updates or "title" in updates
            if needs_rematch:
                row.matched_topic_ids = None  # reset — frontend calls rematch

            await session.flush()
            await session.refresh(row)
            result = _outline_to_dict(row)

    return result


async def delete_outline(outline_id: str, teacher_id: str) -> None:
    """Delete an outline."""
    async with async_session_factory() as session:
        async with session.begin():
            await session.execute(
                delete(TeachingOutline).where(
                    TeachingOutline.outline_id == outline_id,
                    TeachingOutline.teacher_id == teacher_id,
                )
            )


async def reorder_outlines(
    course_id: str, teacher_id: str, order: list[dict[str, Any]],
) -> None:
    """Batch reorder outlines. order is [{"outline_id": ..., "sort_order": ...}]."""
    async with async_session_factory() as session:
        async with session.begin():
            for item in order:
                await session.execute(
                    update(TeachingOutline)
                    .where(
                        TeachingOutline.outline_id == item["outline_id"],
                        TeachingOutline.teacher_id == teacher_id,
                        TeachingOutline.course_id == course_id,
                    )
                    .values(sort_order=item["sort_order"])
                )


async def rematch_outline(
    outline_id: str, teacher_id: str,
) -> list[str]:
    """Re-run topic matching for a single outline."""
    async with async_session_factory() as session:
        async with session.begin():
            result = await session.execute(
                select(TeachingOutline).where(
                    TeachingOutline.outline_id == outline_id,
                    TeachingOutline.teacher_id == teacher_id,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return []

            matched_ids = await auto_match_topics(
                row.course_id,
                row.topics_text or "",
                row.title or "",
            )
            row.matched_topic_ids = json.dumps(matched_ids, ensure_ascii=False)

    return matched_ids


_STOP_WORDS = frozenset(
    "的了在是与和及其对有为被所从到由上下中内外"
    "关于通过进行实现基于面向以及或者但是如果因为"
    "一个这那什么怎么如何可以需要应该已经"
    "不也都还就只才能会要将把让被给用"
    "很非常更最比较十分相当特别"
    "第一二三四五六七八九十"
    "某些每各另又再而且并"
)

_GENERIC_TERMS = frozenset([
    "工程", "安全", "环境", "管理", "方法", "技术", "分析", "设计",
    "系统", "问题", "基础", "概述", "应用", "原理", "概念", "理论",
    "制度", "标准", "规范", "建设", "发展", "评价", "保护", "生产",
    "质量", "控制", "经济", "社会", "职业", "素养", "能力", "意识",
    "法律", "法规", "责任", "要求", "内容", "特点", "作用", "影响",
    "条件", "因素", "措施", "对策", "策略", "规划", "目标", "过程",
    "阶段", "原则", "结构", "组成", "功能", "类型", "特征", "关系",
    "服务", "资源", "成本", "项目", "活动", "人员", "组织", "体系",
    "概论", "导论", "实践", "总结", "复习", "介绍", "研究", "思考",
])


def _extract_core_terms(text: str) -> list[str]:
    """Extract core terms from teacher input text using jieba segmentation.

    Uses both precise and full-mode segmentation to capture domain terms.
    Filters out stop words, generic terms, and tokens shorter than 2 chars.

    Args:
        text: Raw teacher input (topics or title).

    Returns:
        De-duplicated list of core terms.
    """
    segments = re.split(r"[,，;；、/\s]+", text.strip())

    seen: set[str] = set()
    terms: list[str] = []

    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        # Keep original segment if it's meaningful
        if len(seg) >= 2 and seg not in _GENERIC_TERMS and seg not in seen:
            seen.add(seg)
            terms.append(seg)
        # Precise mode
        for w in jieba.cut(seg, cut_all=False):
            w = w.strip()
            if len(w) >= 2 and w not in _STOP_WORDS and w not in _GENERIC_TERMS and w not in seen:
                seen.add(w)
                terms.append(w)
        # Full mode — catches compound terms jieba precise mode may skip
        for w in jieba.cut(seg, cut_all=True):
            w = w.strip()
            if len(w) >= 2 and w not in _STOP_WORDS and w not in _GENERIC_TERMS and w not in seen:
                seen.add(w)
                terms.append(w)

    return terms


def _get_all_topics_for_course(collection: Any, course_id: str) -> list[dict]:
    """Fetch all topic IDs, titles, and keywords for a course from ChromaDB.

    Args:
        collection: ChromaDB collection instance.
        course_id: Course ID to filter by.

    Returns:
        List of dicts with 'id', 'title', and 'keywords' keys.
    """
    try:
        data = collection.get(
            where={"course_id": course_id},
            include=["metadatas", "documents"],
        )
    except Exception:
        return []

    topics: list[dict] = []
    if data and data.get("ids"):
        metadatas = data.get("metadatas") or [{}] * len(data["ids"])
        docs = data.get("documents") or [""] * len(data["ids"])
        for tid, meta, doc in zip(data["ids"], metadatas, docs):
            title = (meta or {}).get("title", "")
            if not title and doc:
                title = doc.split(".")[0].strip()
            # Extract keywords from document: "title. desc. Keywords: kw1, kw2, kw3"
            kw_list: list[str] = []
            if doc and "Keywords: " in doc:
                kw_part = doc.split("Keywords: ", 1)[1]
                kw_list = [k.strip() for k in kw_part.split(", ") if k.strip()]
            topics.append({"id": tid, "title": title, "keywords": kw_list})
    return topics


def _parse_teacher_keywords(topics_text: str) -> list[str]:
    """Parse teacher input into a list of keyword strings.

    Tries JSON array first, then falls back to comma splitting.

    Args:
        topics_text: Raw teacher input.

    Returns:
        List of non-empty keyword strings.
    """
    if not topics_text:
        return []
    text = topics_text.strip()
    # Try JSON array
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(k).strip() for k in parsed if str(k).strip()]
        except (json.JSONDecodeError, TypeError):
            pass
    # Fallback: split by comma / Chinese comma / semicolon
    return [k.strip() for k in re.split(r"[,，;；]+", text) if k.strip()]


def _sync_match_topics(course_id: str, topics_text: str, title: str) -> list[str]:
    """Four-way topic matching against KG topics in ChromaDB.

    Runs synchronously in a thread pool. Combines results from:
    1. Embedding semantic search (threshold 0.80)
    2. Keyword substring match (keyword in title, >= 2 chars)
    3. Reverse containment (title in keyword, title >= 4 chars)
    4. Per-term match (fallback — only when paths 2-3 found nothing for a keyword)

    Args:
        course_id: Course ID to scope the search.
        topics_text: Teacher's topic description text.
        title: Lecture title for additional context.

    Returns:
        List of matched topic IDs (union of all paths).
    """
    if not topics_text and not title:
        return []
    try:
        from src.db.chroma import KNOWLEDGE_TOPICS, get_collection
        collection = get_collection(KNOWLEDGE_TOPICS)

        count = collection.count()
        if count == 0:
            return []

        matched: set[str] = set()

        # --- Path 1: Embedding semantic match (threshold 0.80) ---
        query_text = f"{title}. {topics_text}" if title else topics_text
        results = collection.query(
            query_texts=[query_text],
            n_results=min(5, count),
            where={"course_id": course_id},
        )
        if results and results["ids"] and results["distances"]:
            for tid, dist in zip(results["ids"][0], results["distances"][0]):
                similarity = 1 - dist / 2
                if similarity > 0.80:
                    matched.add(tid)

        path1_count = len(matched)

        # --- Paths 2-4 need all topics and parsed keywords ---
        # NOTE: title is intentionally NOT added as a keyword here.
        # It already participates in Path 1 semantic search via query_text.
        # Adding it as a keyword caused over-matching in Paths 2-4.
        keywords = _parse_teacher_keywords(topics_text)

        if not keywords:
            return list(matched)

        all_topics = _get_all_topics_for_course(collection, course_id)
        if not all_topics:
            return list(matched)

        _ensure_jieba_dict(course_id)

        for kw in keywords:
            if not kw or len(kw) < 2:
                continue

            kw_matched: set[str] = set()

            # --- Path 2: Keyword substring in title (>= 2 chars) ---
            if len(kw) >= 2:
                for topic in all_topics:
                    if kw in topic["title"]:
                        kw_matched.add(topic["id"])

            # --- Path 2b: Keyword matches topic keywords (bidirectional) ---
            for topic in all_topics:
                for tk in topic.get("keywords", []):
                    if kw in tk or tk in kw:
                        kw_matched.add(topic["id"])

            # --- Path 3: Title in keyword (reverse containment, title >= 4 chars) ---
            for topic in all_topics:
                if len(topic["title"]) >= 4 and topic["title"] in kw:
                    kw_matched.add(topic["id"])

            # --- Path 4: jieba per-term match (fallback when paths 2-3 found nothing) ---
            if not kw_matched:
                core_terms = _extract_core_terms(kw)
                for term in core_terms:
                    if term in _GENERIC_TERMS:
                        continue
                    if len(term) < 2:
                        continue
                    for topic in all_topics:
                        # Match against title
                        if term in topic["title"]:
                            kw_matched.add(topic["id"])
                        # Match against keywords
                        for tk in topic.get("keywords", []):
                            if term in tk:
                                kw_matched.add(topic["id"])

            matched.update(kw_matched)

        result_ids = list(matched)[:8]
        logger.debug(
            "match course=%s query=%r: Path1=%d, Paths2-4=%d, total=%d (capped=%d)",
            course_id, query_text[:50], path1_count,
            len(matched) - path1_count, len(matched), len(result_ids),
        )
        return result_ids
    except Exception:
        logger.debug("_sync_match_topics failed for course %s", course_id, exc_info=True)
        return []


def _outline_to_dict(
    row: TeachingOutline, matched_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Convert a TeachingOutline ORM object to a dict."""
    if matched_ids is None:
        if row.matched_topic_ids is not None:
            try:
                matched_ids = json.loads(row.matched_topic_ids)
            except (json.JSONDecodeError, TypeError):
                matched_ids = []
        # else: matched_ids stays None → serialized as JSON null (match not yet done)

    return {
        "outline_id": row.outline_id,
        "course_id": row.course_id,
        "teacher_id": row.teacher_id,
        "lecture_number": row.lecture_number,
        "title": row.title,
        "description": row.description or "",
        "topics_text": row.topics_text or "",
        "class_hours": row.class_hours,
        "sort_order": row.sort_order,
        "matched_topic_ids": matched_ids,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }
