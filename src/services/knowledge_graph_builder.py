"""Knowledge graph auto-builder from textbook PDF/PPT.

Supports large textbooks (300-400 pages) via chapter-based segmentation.
Extracts chapters, knowledge points, and relationships, then persists
to Neo4j and ChromaDB.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
import uuid
from typing import Any, Callable, Coroutine

from langchain_core.prompts import ChatPromptTemplate

from src.agents.llm import get_llm
from src.db.chroma import KNOWLEDGE_TOPICS, get_collection, get_embedding_fn
from src.db.neo4j_client import execute_write
from src.utils.logger import get_logger

logger = get_logger(__name__)


TOPIC_EXTRACTION_PROMPT = """你是一位高校《工程师职业素养》课程的知识体系专家。请从以下教材内容中提取**可教学、可考核的核心知识点**。

## 什么是知识点（必须提取）：
- 学科核心概念和定义（如"危险源的定义与分类"）
- 原理和方法论（如"风险评估矩阵法"、"PDCA循环管理"）
- 分类体系和框架（如"环境污染的三大类型"、"工程项目生命周期阶段"）
- 流程和步骤（如"应急预案编制流程"、"工程招投标程序"）
- 法律法规要点（如"安全生产法的核心条款"、"环境影响评价制度"）
- 计算方法和公式（如"净现值NPV计算方法"、"投资回收期计算"）
- 评价标准和指标（如"工程项目经济评价指标体系"、"职业健康风险等级"）

## 什么不是知识点（必须排除）：
- 人名、生卒年月、个人经历（如"海因里希1886年出生"、"戴明博士曾在日本工作"）
  → 只提取他们提出的理论或方法本身，不提取个人信息
- 具体历史事件和案例经过（如"1986年切尔诺贝利事故的详细经过"、"某工厂2019年爆炸事件"）
  → 只在案例体现了可总结的方法论或教训时提取教训本身
- 教材的章节导言和过渡语（如"本章将介绍..."、"综上所述..."、"下面我们来看..."）
- 具体统计数据和数字（如"2020年全国安全事故发生率为3.2%"、"GDP增长6.1%"）
- 参考文献、引用出处、教材注释
- 课后习题和思考题
- 图表编号和图注（如"如图3-1所示"、"参见表2-3"）

## 输出要求：
- 每个知识点的 title 必须是**可以直接作为考试范围的短语**（5-20个汉字）
- description 是对该知识点核心内容的**概括总结**（不是抄原文，是用自己的话）
- keywords 只提取**学科专业术语**，不要人名和地名
- difficulty：1=能直接背诵的定义 2=需简单理解 3=需要理解推理 4=需要综合分析 5=需要创造性应用
- bloom_level：记忆/理解/应用/分析/评价/创造
- 通常每段内容提取 2-5 个知识点，宁缺毋滥

## 示例（以工程师职业素养课程为参考）：

输入文本：
"危险源是指可能导致人员伤害、职业病、财产损失、环境破坏的根源或状态。按能量释放理论，
危险源分为两大类：第一类危险源是系统中存在的、可能发生意外释放的能量或危险物质；
第二类危险源是导致约束、限制能量措施失效或破坏的各种不安全因素。
海因里希于1931年提出了事故因果连锁理论（又称多米诺骨牌理论），指出工业事故的发生
不是一个孤立事件，而是一系列原因事件相继发生的结果。根据该理论，企业安全工作的中心
就是防止人的不安全行为，消除机械的或物质的不安全状态。据统计，我国2022年各类
生产安全事故共发生5.2万起。"

正确提取：
[
    {{
        "title": "危险源的定义与分类",
        "description": "危险源是可能导致伤害或损失的根源。按能量释放理论分为两类：第一类是可能意外释放的能量或危险物质，第二类是导致约束措施失效的不安全因素。",
        "keywords": ["危险源", "能量释放理论", "第一类危险源", "第二类危险源"],
        "difficulty": 2,
        "bloom_level": "理解"
    }},
    {{
        "title": "事故因果连锁理论",
        "description": "也称多米诺骨牌理论，指出工业事故是一系列原因事件相继发生的结果，安全管理核心是防止人的不安全行为和消除物的不安全状态。",
        "keywords": ["事故因果连锁", "多米诺骨牌理论", "不安全行为", "不安全状态"],
        "difficulty": 2,
        "bloom_level": "理解"
    }}
]

以下提取是错误的（不要这样做）：
- ✗ {{"title": "海因里希"}} — 这是人名，不是知识点
- ✗ {{"title": "1931年的安全理论研究"}} — 以年份开头，不是知识点
- ✗ {{"title": "2022年安全事故统计数据"}} — 统计数字，不是知识点
- ✗ {{"title": "人员伤害和财产损失的后果"}} — 这是定义的一部分，粒度太细
- ✗ {{"title": "本章介绍危险源相关概念"}} — 这是教材导言

---
以下是《{course_name}》第{ch_num}章「{ch_title}」的内容{segment_hint}：

{text}

输出 JSON 数组。只输出 JSON，不要其他任何文字。"""

# Bloom 认知层次关键词映射
BLOOM_KEYWORD_MAP: dict[str, list[str]] = {
    "记忆": ["定义", "列举", "识别", "命名", "描述", "背诵", "复述", "指出"],
    "理解": ["解释", "说明", "概括", "归纳", "比较", "区分", "举例", "分类", "理解"],
    "应用": ["运用", "计算", "应用", "实施", "操作", "执行", "使用", "解决", "示范"],
    "分析": ["分析", "比较", "对比", "区别", "推断", "鉴别", "关联", "检验", "推理"],
    "评价": ["评价", "评估", "判断", "论证", "批判", "选择", "决策", "辩护", "质疑"],
    "创造": ["设计", "创造", "规划", "构建", "提出", "综合", "制定", "开发", "创新"],
}

# Bloom 认知层次 → difficulty 合理范围
BLOOM_DIFFICULTY_RANGE: dict[str, tuple[int, int]] = {
    "记忆": (1, 2),
    "理解": (1, 3),
    "应用": (2, 4),
    "分析": (3, 5),
    "评价": (3, 5),
    "创造": (4, 5),
}

# Bloom 层次顺序（用于比较距离）
BLOOM_ORDER: list[str] = ["记忆", "理解", "应用", "分析", "评价", "创造"]

# 常见中文姓氏（用于人名过滤）
_COMMON_SURNAMES: set[str] = {
    "赵", "钱", "孙", "李", "周", "吴", "郑", "王", "冯", "陈",
    "褚", "卫", "蒋", "沈", "韩", "杨", "朱", "秦", "尤", "许",
    "何", "吕", "施", "张", "孔", "曹", "严", "华", "金", "魏",
    "陶", "姜", "戚", "谢", "邹", "喻", "柏", "章", "苏", "潘",
    "葛", "范", "彭", "鲁", "韦", "昌", "马", "苗", "凤", "花",
    "方", "俞", "任", "袁", "柳", "唐", "罗", "薛", "雷", "贺",
    "倪", "汤", "滕", "殷", "罗", "毕", "郝", "邬", "安", "常",
    "于", "时", "傅", "皮", "卞", "齐", "康", "伍", "余", "元",
    "卜", "顾", "孟", "黄", "穆", "萧", "尹", "姚", "邵", "湛",
    "汪", "祁", "毛", "禹", "狄", "米", "贝", "明", "臧", "计",
    "伏", "成", "戴", "谈", "宋", "茅", "庞", "熊", "纪", "舒",
    "屈", "项", "祝", "董", "梁", "杜", "阮", "蓝", "闵", "席",
    "季", "麻", "强", "贾", "路", "娄", "危", "江", "童", "颜",
    "郭", "梅", "盛", "林", "刁", "钟", "徐", "邱", "骆", "高",
    "夏", "蔡", "田", "樊", "胡", "凌", "霍", "虞", "万", "支",
    "柯", "昝", "管", "卢", "莫", "经", "房", "裘", "缪", "干",
    "解", "应", "宗", "丁", "宣", "贲", "邓", "郁", "单", "杭",
    "洪", "包", "诸", "左", "石", "崔", "吉", "龚", "程", "嵇",
    "邢", "滑", "裴", "陆", "荣", "翁", "荀", "羊", "惠", "甄",
}

# 专业术语后缀（含这些后缀的词不太可能是人名）
_TERM_SUFFIXES: tuple[str, ...] = (
    "法", "论", "学", "率", "度", "值", "性", "制", "式", "化",
    "量", "力", "源", "型", "级", "类", "层", "期", "段", "体",
    "素", "能", "标", "准", "则", "规", "章", "策", "案", "图",
)


class KnowledgeGraphBuilder:
    """Builds knowledge graph from textbook files."""

    MAX_CHARS_PER_REQUEST = 8000
    MAX_SEGMENTS_PER_CHAPTER = 4
    CONCURRENT_CHAPTERS = 3
    CONCURRENT_NEO4J = 5

    def __init__(self) -> None:
        self.llm = get_llm(temperature=0.3)

    DEDUP_SIMILARITY_THRESHOLD = 0.85

    async def build_from_file(
        self,
        file_path: str,
        file_type: str,
        course_id: str,
        course_name: str,
        teacher_id: str = "",
        textbook_id: str = "",
        merge_mode: str = "auto",
        progress_callback: Callable[[str], Coroutine[Any, Any, None]] | None = None,
    ) -> dict[str, int]:
        """Main entry point: build KG from a textbook file.

        Args:
            file_path: Path to the textbook file.
            file_type: "pdf" or "pptx".
            course_id: Course ID for isolation.
            course_name: Course name for LLM context.
            teacher_id: Teacher ID for notifications.
            textbook_id: Textbook ID for multi-textbook tracking.
            merge_mode: "auto" (check existing), "rebuild" (clear + save), "append" (dedup + append).
            progress_callback: Optional async callback for progress updates.

        Returns:
            Stats dict with chapters/topics/relationships counts.
        """
        async def _progress(msg: str) -> None:
            logger.info("KG build [%s]: %s", course_id, msg)
            if progress_callback:
                await progress_callback(msg)

        # Determine effective merge mode
        if merge_mode == "auto":
            existing_count = await self._get_existing_topic_count(course_id)
            effective_mode = "append" if existing_count > 0 else "rebuild"
            await _progress(f"Auto merge_mode → {effective_mode} (existing topics: {existing_count})")
        else:
            effective_mode = merge_mode

        await _progress("Extracting pages...")
        pages = await self._extract_pages(file_path, file_type)
        if not pages:
            raise ValueError("Failed to extract any pages from the file")
        await _progress(f"Extracted {len(pages)} pages")

        t_stage = time.time()
        await _progress("Identifying chapters...")
        chapters = await self._identify_chapters(pages, course_name)
        await _progress(f"Found {len(chapters)} chapters ({time.time() - t_stage:.1f}s)")

        t_stage = time.time()
        await _progress("Extracting knowledge points...")
        semaphore = asyncio.Semaphore(self.CONCURRENT_CHAPTERS)
        completed = 0

        async def process_chapter(chapter: dict[str, Any]) -> list[dict[str, Any]]:
            nonlocal completed
            async with semaphore:
                chapter_text = self._get_chapter_text(pages, chapter)
                topics = await self._extract_topics_chunked(chapter, chapter_text, course_name)
                completed += 1
                await _progress(f"Completed chapter {completed}/{len(chapters)}: {chapter.get('title', '')}")
                return topics

        results = await asyncio.gather(*[process_chapter(ch) for ch in chapters])
        all_topics: list[dict[str, Any]] = [t for result in results for t in result]

        await _progress(f"Extracted {len(all_topics)} knowledge points total ({time.time() - t_stage:.1f}s)")

        # Layer 3: LLM-as-Judge review
        t_stage = time.time()
        await _progress("正在评审知识点质量...")
        all_topics = await self._review_topics_by_judge(all_topics, course_name)
        await _progress(f"Quality review: {len(all_topics)} topics retained ({time.time() - t_stage:.1f}s)")

        # Layer 5: Cross-chapter consistency check
        t_stage = time.time()
        await _progress("正在检查跨章节一致性...")
        all_topics, extra_relationships = await self._global_consistency_check(all_topics, course_name)
        await _progress(f"Consistency check: {len(all_topics)} topics, {len(extra_relationships)} extra rels ({time.time() - t_stage:.1f}s)")

        # Layer 6: Relationship inference
        t_stage = time.time()
        await _progress("正在分析知识点关系...")
        relationships = await self._infer_relationships_batched(all_topics)
        # Merge extra relationships from Layer 5
        relationships.extend(extra_relationships)
        await _progress(f"Found {len(relationships)} relationships ({time.time() - t_stage:.1f}s)")

        if effective_mode == "rebuild":
            # Clear existing KG then save fresh
            await _progress("Clearing existing KG (rebuild mode)...")
            await self._clear_course_kg(course_id)

            t_stage = time.time()
            await _progress("正在保存知识图谱...")
            await self._save_to_neo4j(course_id, course_name, chapters, all_topics, relationships)
            await _progress(f"Neo4j saved ({time.time() - t_stage:.1f}s)")

            t_stage = time.time()
            await self._save_to_chroma(course_id, all_topics)
            await _progress(f"ChromaDB saved ({time.time() - t_stage:.1f}s)")
        else:
            # Append mode: dedup then merge
            t_stage = time.time()
            await _progress("Deduplicating against existing topics...")
            existing_ids = await self._get_existing_topic_ids(course_id)
            new_topics = await self._deduplicate_topics(all_topics, course_id)
            new_relationships = self._filter_relationships_for_new_topics(
                relationships, new_topics, existing_ids,
            )
            await _progress(
                f"After dedup: {len(new_topics)} new topics, "
                f"{len(new_relationships)} new relationships ({time.time() - t_stage:.1f}s)"
            )

            if new_topics:
                t_stage = time.time()
                await _progress("Appending to Neo4j...")
                await self._append_to_neo4j(course_id, course_name, new_topics, new_relationships)
                await _progress(f"Neo4j appended ({time.time() - t_stage:.1f}s)")

                t_stage = time.time()
                await _progress("Appending to ChromaDB...")
                await self._append_to_chroma(course_id, new_topics)
                await _progress(f"ChromaDB appended ({time.time() - t_stage:.1f}s)")

            all_topics = new_topics
            relationships = new_relationships

        # Layer 7: Graph structure validation
        t_stage = time.time()
        await _progress("正在校验图谱结构...")
        validation_report = await self._validate_graph_structure(course_id)
        await _progress(f"Validation complete ({time.time() - t_stage:.1f}s)")

        # Update textbook record in MongoDB
        if textbook_id:
            await self._update_textbook_record(
                textbook_id, course_id, len(all_topics), len(relationships),
            )

        result = {
            "chapters": len(chapters),
            "topics": len(all_topics),
            "relationships": len(relationships),
            "merge_mode": effective_mode,
            "validation": validation_report,
        }
        await _progress("知识图谱构建完成！")
        logger.info("KG build complete: %s", {k: v for k, v in result.items() if k != "validation"})
        return result

    # ── Multi-textbook helpers ──────────────────────────────────

    async def _get_existing_topic_count(self, course_id: str) -> int:
        """Count existing topics for a course in Neo4j."""
        from src.db.neo4j_client import execute_query
        records = await execute_query(
            "MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic) RETURN count(t) AS cnt",
            {"cid": course_id},
        )
        return records[0]["cnt"] if records else 0

    async def _get_existing_topic_ids(self, course_id: str) -> set[str]:
        """Get all existing topic IDs for a course from Neo4j."""
        from src.db.neo4j_client import execute_query
        records = await execute_query(
            "MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic) RETURN t.topic_id AS tid",
            {"cid": course_id},
        )
        return {r["tid"] for r in records}

    async def _deduplicate_topics(
        self, new_topics: list[dict[str, Any]], course_id: str,
    ) -> list[dict[str, Any]]:
        """Filter out topics that are too similar to existing ones in ChromaDB."""
        from src.db.chroma import KNOWLEDGE_TOPICS, get_collection
        collection = get_collection(KNOWLEDGE_TOPICS)

        # Check collection count to avoid querying empty collection
        try:
            count = collection.count()
        except Exception:
            count = 0
        if count == 0:
            return new_topics

        unique: list[dict[str, Any]] = []
        for topic in new_topics:
            query_text = f"{topic.get('title', '')}. {topic.get('description', '')}"
            try:
                results = collection.query(
                    query_texts=[query_text],
                    n_results=1,
                    where={"course_id": course_id},
                )
                if results and results["distances"] and results["distances"][0]:
                    # ChromaDB cosine distance: 0 = identical, 2 = opposite
                    # similarity = 1 - distance/2 for cosine
                    distance = results["distances"][0][0]
                    similarity = 1 - distance / 2
                    if similarity > self.DEDUP_SIMILARITY_THRESHOLD:
                        logger.debug(
                            "Skipping duplicate topic '%s' (similarity=%.2f)",
                            topic.get("title", ""), similarity,
                        )
                        continue
            except Exception:
                logger.debug("ChromaDB dedup query failed for topic '%s'", topic.get("title", ""))

            unique.append(topic)

        logger.info(
            "Dedup: %d input → %d unique topics for course %s",
            len(new_topics), len(unique), course_id,
        )
        return unique

    def _filter_relationships_for_new_topics(
        self,
        relationships: list[dict[str, Any]],
        new_topics: list[dict[str, Any]],
        existing_ids: set[str],
    ) -> list[dict[str, Any]]:
        """Keep relationships where at least one end is a new topic, and both ends exist."""
        new_ids = {t["topic_id"] for t in new_topics}
        all_ids = new_ids | existing_ids
        return [
            r for r in relationships
            if (r.get("from_id") in new_ids or r.get("to_id") in new_ids)
            and r.get("from_id") in all_ids
            and r.get("to_id") in all_ids
        ]

    async def _clear_course_kg(self, course_id: str) -> None:
        """Clear existing KG data for a course from Neo4j and ChromaDB."""
        # Clear Neo4j
        await execute_write(
            """
            MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
            OPTIONAL MATCH (t)-[r]-()
            DELETE r, t
            """,
            {"cid": course_id},
        )
        # Clear ChromaDB knowledge_topics for this course
        try:
            collection = get_collection(KNOWLEDGE_TOPICS)
            # Get IDs to delete
            existing = collection.get(where={"course_id": course_id})
            if existing and existing["ids"]:
                collection.delete(ids=existing["ids"])
                logger.info("Cleared %d ChromaDB topics for course %s", len(existing["ids"]), course_id)
        except Exception:
            logger.debug("ChromaDB clear failed for course %s (may be empty)", course_id)

    async def _append_to_neo4j(
        self,
        course_id: str,
        course_name: str,
        new_topics: list[dict[str, Any]],
        new_relationships: list[dict[str, Any]],
    ) -> None:
        """Append new topics and relationships to Neo4j using MERGE."""
        # Ensure course node exists
        await execute_write(
            """
            MERGE (c:Course {course_id: $cid})
            SET c.course_name = $name, c.updated_at = datetime()
            """,
            {"cid": course_id, "name": course_name},
        )

        neo4j_sem = asyncio.Semaphore(self.CONCURRENT_NEO4J)

        async def create_topic(topic: dict[str, Any]) -> None:
            async with neo4j_sem:
                await execute_write(
                    """
                    MERGE (t:Topic {topic_id: $tid})
                    SET t.title = $title,
                        t.description = $desc,
                        t.keywords = $kw,
                        t.difficulty = $diff,
                        t.bloom_level = $bloom,
                        t.chapter_number = $ch_num,
                        t.chapter_title = $ch_title
                    WITH t
                    MATCH (c:Course {course_id: $cid})
                    MERGE (c)-[:COVERS]->(t)
                    """,
                    {
                        "tid": topic["topic_id"],
                        "title": topic.get("title", ""),
                        "desc": topic.get("description", ""),
                        "kw": topic.get("keywords", []),
                        "diff": topic.get("difficulty", 3),
                        "bloom": topic.get("bloom_level", "understand"),
                        "ch_num": topic.get("chapter_number", 0),
                        "ch_title": topic.get("chapter_title", ""),
                        "cid": course_id,
                    },
                )

        await asyncio.gather(*[create_topic(t) for t in new_topics])

        async def create_relationship(rel: dict[str, Any]) -> None:
            async with neo4j_sem:
                rel_type = rel.get("relation", "KNOWLEDGE_LINK")
                rel_type = re.sub(r"[^A-Z_]", "_", rel_type.upper())
                await execute_write(
                    f"""
                    MATCH (a:Topic {{topic_id: $fid}})
                    MATCH (b:Topic {{topic_id: $tid}})
                    MERGE (a)-[:{rel_type} {{reason: $reason}}]->(b)
                    """,
                    {
                        "fid": rel["from_id"],
                        "tid": rel["to_id"],
                        "reason": rel.get("reason", ""),
                    },
                )

        await asyncio.gather(*[create_relationship(r) for r in new_relationships])
        logger.info(
            "Appended %d topics, %d relationships to Neo4j for course %s",
            len(new_topics), len(new_relationships), course_id,
        )

    async def _append_to_chroma(
        self, course_id: str, new_topics: list[dict[str, Any]],
    ) -> None:
        """Upsert new topics into ChromaDB knowledge_topics collection."""
        collection = get_collection(KNOWLEDGE_TOPICS)
        ids, documents, metadatas = [], [], []
        for topic in new_topics:
            tid = topic["topic_id"]
            embed_text = (
                f"{topic.get('title', '')}. "
                f"{topic.get('description', '')}. "
                f"Keywords: {', '.join(topic.get('keywords', []))}"
            )
            meta = {
                "course_id": course_id,
                "chapter_number": topic.get("chapter_number", 0),
                "difficulty": topic.get("difficulty", 3),
                "title": topic.get("title", ""),
            }
            ids.append(tid)
            documents.append(embed_text)
            metadatas.append(meta)

        batch_size = 32
        for i in range(0, len(ids), batch_size):
            collection.upsert(
                ids=ids[i:i + batch_size],
                documents=documents[i:i + batch_size],
                metadatas=metadatas[i:i + batch_size],
            )
        logger.info("Appended %d topics to ChromaDB for course %s", len(new_topics), course_id)

    async def _update_textbook_record(
        self, textbook_id: str, course_id: str, topic_count: int, rel_count: int,
    ) -> None:
        """Update MongoDB textbooks doc with kg_built status."""
        try:
            from src.db.mongodb import get_mongo_db
            db = get_mongo_db()
            await db["textbooks"].update_one(
                {"textbook_id": textbook_id},
                {"$set": {
                    "kg_built": True,
                    "topic_count": topic_count,
                    "relationship_count": rel_count,
                }},
            )
        except Exception:
            logger.debug("Failed to update textbook record %s", textbook_id)

    # ── Page extraction ─────────────────────────────────────────

    async def _extract_pages(self, path: str, file_type: str) -> list[dict[str, Any]]:
        """Extract all pages/slides as text."""
        loop = asyncio.get_running_loop()
        if file_type == "pdf":
            return await loop.run_in_executor(None, self._extract_pdf_pages, path)
        elif file_type in ("pptx", "ppt"):
            return await loop.run_in_executor(None, self._extract_pptx_slides, path)
        return []

    def _extract_pdf_pages(self, path: str) -> list[dict[str, Any]]:
        """Extract text from each PDF page."""
        import fitz

        doc = fitz.open(path)
        pages = []
        for i, page in enumerate(doc):
            text = page.get_text().strip()
            if text:
                pages.append({"page": i + 1, "text": text})
        doc.close()
        return pages

    def _extract_pptx_slides(self, path: str) -> list[dict[str, Any]]:
        """Extract text from each PPTX slide."""
        from pptx import Presentation

        prs = Presentation(path)
        pages = []
        for i, slide in enumerate(prs.slides):
            texts = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        t = para.text.strip()
                        if t:
                            texts.append(t)
            if texts:
                pages.append({"page": i + 1, "text": "\n".join(texts)})
        return pages

    # ── Chapter identification ──────────────────────────────────

    # Chinese numeral → int mapping for regex chapter detection
    _CH_NUM_MAP: dict[str, int] = {
        "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
        "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12, "十三": 13,
        "十四": 14, "十五": 15, "十六": 16, "十七": 17, "十八": 18,
        "十九": 19, "二十": 20,
    }

    def _detect_chapters_by_regex(
        self, pages: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Detect chapter headings by regex scanning all pages."""
        pattern = re.compile(r"^(第[一二三四五六七八九十\d]+章)\s*(.*)")
        chapters: list[dict[str, Any]] = []
        seen: set[int] = set()

        for page in pages:
            for line in page["text"].split("\n"):
                line = line.strip()
                m = pattern.match(line)
                if not m or len(line) >= 40:
                    continue
                num_str = m.group(1)[1:-1]  # strip 第...章
                ch_num: int | None = self._CH_NUM_MAP.get(num_str)
                if ch_num is None and num_str.isdigit():
                    ch_num = int(num_str)
                if ch_num is None or ch_num in seen:
                    continue
                seen.add(ch_num)
                title = m.group(2).strip()
                chapters.append({
                    "chapter_number": ch_num,
                    "title": title,
                    "start_page": page["page"],
                    "end_page": -1,
                })

        chapters.sort(key=lambda c: c["chapter_number"])
        return chapters

    async def _identify_chapters(
        self, pages: list[dict[str, Any]], course_name: str,
    ) -> list[dict[str, Any]]:
        """Identify chapter structure using regex first, LLM as fallback."""
        # Step 1: try regex-based detection across ALL pages
        regex_chapters = self._detect_chapters_by_regex(pages)
        if len(regex_chapters) >= 3:
            logger.info("Detected %d chapters via regex", len(regex_chapters))
            return self._guess_page_ranges(pages, regex_chapters)

        # Step 2: fallback to LLM
        toc_text = "\n---\n".join(
            f"[Page {p['page']}] {p['text'][:500]}" for p in pages[:30]
        )

        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a textbook structure analyzer."),
            ("human", (
                "Below is the first part of a textbook for the course '{course_name}'.\n\n"
                "{toc_text}\n\n"
                "Identify all chapters/sections. For each chapter, output:\n"
                "- chapter_number (int)\n"
                "- title (string)\n"
                "- start_page (int, estimated)\n"
                "- end_page (int, estimated, use -1 if unknown)\n\n"
                "Output ONLY a JSON array. Example:\n"
                '[{{"chapter_number": 1, "title": "Introduction", "start_page": 1, "end_page": 30}}]\n'
            )),
        ])

        msg = await self.llm.ainvoke(
            prompt.format_messages(course_name=course_name, toc_text=toc_text[:6000]),
        )
        await asyncio.sleep(0.1)

        chapters = self._parse_json(msg.content)
        if not chapters:
            chapters = self._fallback_chapters(pages)

        # Guess page ranges if end_page is -1
        chapters = self._guess_page_ranges(pages, chapters)
        return chapters

    def _guess_page_ranges(
        self, pages: list[dict[str, Any]], chapters: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Fill in missing end_page values based on next chapter's start."""
        max_page = pages[-1]["page"] if pages else 1
        for i, ch in enumerate(chapters):
            if ch.get("end_page", -1) <= 0:
                if i + 1 < len(chapters):
                    ch["end_page"] = chapters[i + 1].get("start_page", max_page) - 1
                else:
                    ch["end_page"] = max_page
        return chapters

    def _fallback_chapters(self, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Fallback: split pages into ~30-page chunks."""
        chunk_size = 30
        chapters = []
        for i in range(0, len(pages), chunk_size):
            ch_pages = pages[i:i + chunk_size]
            chapters.append({
                "chapter_number": len(chapters) + 1,
                "title": f"Section {len(chapters) + 1}",
                "start_page": ch_pages[0]["page"],
                "end_page": ch_pages[-1]["page"],
            })
        return chapters

    def _get_chapter_text(
        self, pages: list[dict[str, Any]], chapter: dict[str, Any],
    ) -> str:
        """Get concatenated text for a chapter's page range."""
        start = chapter.get("start_page", 1)
        end = chapter.get("end_page", start + 30)
        chapter_pages = [p for p in pages if start <= p["page"] <= end]
        return "\n\n".join(p["text"] for p in chapter_pages)

    # ── Knowledge point extraction ──────────────────────────────

    async def _extract_topics_chunked(
        self,
        chapter: dict[str, Any],
        chapter_text: str,
        course_name: str,
    ) -> list[dict[str, Any]]:
        """Extract topics from a chapter, splitting long chapters into segments."""
        if len(chapter_text) <= self.MAX_CHARS_PER_REQUEST:
            return await self._extract_topics_single(chapter, chapter_text, course_name)

        segments = self._split_chapter_into_segments(chapter_text)
        tasks = [
            self._extract_topics_single(
                chapter, segment, course_name,
                f"(Chapter {chapter.get('chapter_number', '?')}, part {i+1}/{len(segments)})",
            )
            for i, segment in enumerate(segments)
        ]
        seg_results = await asyncio.gather(*tasks)
        all_topics: list[dict[str, Any]] = [t for result in seg_results for t in result]

        merged = await self._merge_and_deduplicate_topics(all_topics, chapter)
        return merged

    def _split_chapter_into_segments(self, text: str) -> list[str]:
        """Split text into segments at paragraph boundaries."""
        paragraphs = text.split("\n\n")
        segments: list[str] = []
        current = ""

        for para in paragraphs:
            if len(current) + len(para) + 2 <= self.MAX_CHARS_PER_REQUEST:
                current += para + "\n\n"
            else:
                if current.strip():
                    segments.append(current.strip())
                current = para + "\n\n"
        if current.strip():
            segments.append(current.strip())

        # Merge smallest adjacent segments if over limit
        while len(segments) > self.MAX_SEGMENTS_PER_CHAPTER:
            min_idx = min(
                range(len(segments) - 1),
                key=lambda i: len(segments[i]) + len(segments[i + 1]),
            )
            segments[min_idx] = segments[min_idx] + "\n\n" + segments[min_idx + 1]
            segments.pop(min_idx + 1)

        return segments

    async def _extract_topics_single(
        self,
        chapter: dict[str, Any],
        text: str,
        course_name: str,
        segment_hint: str = "",
    ) -> list[dict[str, Any]]:
        """Extract knowledge points from a single text chunk."""
        ch_num = chapter.get("chapter_number", 0)
        ch_title = chapter.get("title", "")

        prompt = ChatPromptTemplate.from_messages([
            ("human", TOPIC_EXTRACTION_PROMPT),
        ])

        msg = await self.llm.ainvoke(
            prompt.format_messages(
                course_name=course_name,
                ch_num=ch_num,
                ch_title=ch_title,
                segment_hint=segment_hint,
                text=text[:self.MAX_CHARS_PER_REQUEST],
            ),
        )
        await asyncio.sleep(0.1)

        topics = self._parse_json(msg.content)
        # Ensure each topic has required fields and chapter info
        for t in topics:
            t.setdefault("topic_id", f"TP_{uuid.uuid4().hex[:8]}")
            t.setdefault("title", "")
            t.setdefault("description", "")
            t.setdefault("keywords", [])
            t.setdefault("difficulty", 3)
            t.setdefault("bloom_level", "理解")
            t["chapter_number"] = ch_num
            t["chapter_title"] = ch_title

        # Layer 2: rule-based filtering
        before_count = len(topics)
        topics = self._filter_low_quality_topics(topics)
        if before_count != len(topics):
            logger.info(
                "Layer 2 filter: %d → %d topics (ch %s)",
                before_count, len(topics), ch_num,
            )

        # Layer 4: Bloom level validation
        topics = self._validate_bloom_level(topics)

        return topics

    # ── Layer 2: Rule-based filtering ──────────────────────────

    # Compiled regexes for title filtering
    _RE_FOREIGN_NAME = re.compile(r"^[\u4e00-\u9fff]+·[\u4e00-\u9fff]+$")
    _RE_ENGLISH_NAME = re.compile(r"^[A-Z][a-z]+ [A-Z][a-z]+")
    _RE_YEAR_START = re.compile(r"^\d{4}年")
    _RE_CHAPTER_HEADING = re.compile(r"^第[一二三四五六七八九十\d]+[章节篇]")
    _RE_EXAMPLE_START = re.compile(r"^(例如|比如|如|以.{2,6}为例)")
    _RE_STRUCTURAL_SUFFIX = re.compile(r"(简介|概述|小结|总结|引言|导言|前言)$")
    _RE_SECTION_START = re.compile(r"^(本章|本节)")
    _RE_FIGURE_REF = re.compile(r"(如图|如表|参见|见图|见表)\s*\d")

    def _filter_low_quality_topics(
        self, topics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Layer 2: rule-based filtering of low-quality topics."""
        filtered: list[dict[str, Any]] = []
        for t in topics:
            title = t.get("title", "").strip()
            desc = t.get("description", "").strip()

            # Length checks
            if len(title) < 3 or len(title) > 30:
                continue
            if len(desc) < 10:
                continue

            # Regex checks on title
            if any(pat.search(title) for pat in (
                self._RE_FOREIGN_NAME,
                self._RE_ENGLISH_NAME,
                self._RE_YEAR_START,
                self._RE_CHAPTER_HEADING,
                self._RE_EXAMPLE_START,
                self._RE_STRUCTURAL_SUFFIX,
                self._RE_SECTION_START,
                self._RE_FIGURE_REF,
            )):
                continue

            # Clean keywords: remove suspected person names
            if t.get("keywords"):
                t["keywords"] = [kw for kw in t["keywords"] if not self._is_likely_person_name(kw)]

            filtered.append(t)
        return filtered

    @staticmethod
    def _is_likely_person_name(text: str) -> bool:
        """Check if a keyword looks like a Chinese person name."""
        text = text.strip()
        if len(text) < 2 or len(text) > 3:
            return False
        # Must be all Chinese characters
        if not all("\u4e00" <= ch <= "\u9fff" for ch in text):
            return False
        # First char must be a common surname
        if text[0] not in _COMMON_SURNAMES:
            return False
        # If it ends with a professional term suffix, it's not a name
        if text.endswith(_TERM_SUFFIXES):
            return False
        return True

    # ── Layer 4: Bloom level validation ──────────────────────────

    def _validate_bloom_level(
        self, topics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Layer 4: validate and correct bloom_level and difficulty."""
        for t in topics:
            text_for_match = f"{t.get('title', '')} {t.get('description', '')}"
            declared = t.get("bloom_level", "理解")

            # Count keyword hits for each level
            hit_counts: dict[str, int] = {}
            for level, keywords in BLOOM_KEYWORD_MAP.items():
                count = sum(1 for kw in keywords if kw in text_for_match)
                hit_counts[level] = count

            max_hits = max(hit_counts.values()) if hit_counts else 0
            if max_hits > 0:
                inferred = max(hit_counts, key=lambda k: hit_counts[k])

                # If difference > 1 level, use inferred value
                if declared in BLOOM_ORDER and inferred in BLOOM_ORDER:
                    declared_idx = BLOOM_ORDER.index(declared)
                    inferred_idx = BLOOM_ORDER.index(inferred)
                    if abs(declared_idx - inferred_idx) > 1:
                        t["bloom_level"] = inferred

            # Validate difficulty against bloom level
            bloom = t.get("bloom_level", "理解")
            if bloom in BLOOM_DIFFICULTY_RANGE:
                low, high = BLOOM_DIFFICULTY_RANGE[bloom]
                diff = t.get("difficulty", 3)
                if diff < low:
                    t["difficulty"] = low
                elif diff > high:
                    t["difficulty"] = high

        return topics

    async def _merge_and_deduplicate_topics(
        self,
        topics: list[dict[str, Any]],
        chapter: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Merge and deduplicate topics from multiple segments using LLM."""
        if len(topics) <= 8:
            return self._simple_deduplicate(topics)

        topic_summaries = "\n".join(
            f"- {t['topic_id']}: {t['title']} ({t.get('description', '')[:80]})"
            for t in topics
        )

        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a knowledge point deduplication assistant."),
            ("human", (
                "Chapter: {ch_title}\n\n"
                "Below are knowledge points extracted from multiple segments. "
                "Some may be duplicates, near-duplicates, or not real knowledge points.\n\n"
                "{topic_summaries}\n\n"
                "请执行以下操作：\n"
                "1. 删除不是知识点的条目（人名、年份、导言、案例细节等）\n"
                "2. 合并语义重复的知识点\n"
                "3. 只保留**可教学、可考核**的核心概念\n"
                "4. 最终保留 5-8 个最重要、最独立的知识点\n\n"
                "Return their topic_ids as a JSON array of strings.\n"
                "Output ONLY a JSON array."
            )),
        ])

        msg = await self.llm.ainvoke(
            prompt.format_messages(
                ch_title=chapter.get("title", ""),
                topic_summaries=topic_summaries[:6000],
            ),
        )
        await asyncio.sleep(0.1)

        keep_ids = self._parse_json(msg.content)
        if keep_ids and isinstance(keep_ids[0], str):
            id_set = set(keep_ids)
            return [t for t in topics if t["topic_id"] in id_set]

        return self._simple_deduplicate(topics)

    def _simple_deduplicate(self, topics: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Simple deduplication by title similarity."""
        seen_titles: set[str] = set()
        unique: list[dict[str, Any]] = []
        for t in topics:
            title_key = t.get("title", "").strip().lower()
            if title_key and title_key not in seen_titles:
                seen_titles.add(title_key)
                unique.append(t)
        return unique

    # ── Layer 3: LLM-as-Judge review ─────────────────────────────

    async def _review_topics_by_judge(
        self,
        topics: list[dict[str, Any]],
        course_name: str,
    ) -> list[dict[str, Any]]:
        """Layer 3: LLM-as-Judge reviews each topic for quality."""
        if len(topics) <= 10:
            logger.info("Layer 3 skipped: only %d topics", len(topics))
            return topics

        batch_size = 20
        kept: list[dict[str, Any]] = []

        for i in range(0, len(topics), batch_size):
            batch = topics[i:i + batch_size]
            topic_list = json.dumps(
                [{"id": t["topic_id"], "title": t.get("title", ""), "description": t.get("description", "")}
                 for t in batch],
                ensure_ascii=False, indent=2,
            )

            prompt = ChatPromptTemplate.from_messages([
                ("system", "你是一位课程知识体系质量评审专家。"),
                ("human", (
                    "课程：{course_name}\n\n"
                    "以下是从教材中提取的知识点，请对每个知识点按三个维度打分：\n"
                    "- 教学价值（0-2分）：是否是可教学、可考核的核心概念\n"
                    "- 表述质量（0-2分）：标题是否精准简洁、description是否有实质内容\n"
                    "- 独立性（0-1分）：是否独立成立（而非其他知识点的附属细节）\n\n"
                    "知识点列表：\n{topic_list}\n\n"
                    "对每个知识点输出：\n"
                    '- 总分 >= 4 → {{"id": "...", "action": "keep"}}\n'
                    '- 总分 2-3 → {{"id": "...", "action": "revise", "revised_title": "修正后的标题"}}\n'
                    '- 总分 <= 1 → {{"id": "...", "action": "remove"}}\n\n'
                    "输出 JSON 数组。只输出 JSON，不要其他文字。"
                )),
            ])

            msg = await self.llm.ainvoke(
                prompt.format_messages(course_name=course_name, topic_list=topic_list),
            )
            await asyncio.sleep(0.1)

            reviews = self._parse_json(msg.content)
            review_map: dict[str, dict[str, Any]] = {}
            for r in reviews:
                if isinstance(r, dict) and "id" in r:
                    review_map[r["id"]] = r

            for t in batch:
                tid = t["topic_id"]
                review = review_map.get(tid)
                if not review:
                    # No review = keep by default
                    kept.append(t)
                    continue
                action = review.get("action", "keep")
                if action == "keep":
                    kept.append(t)
                elif action == "revise":
                    revised = review.get("revised_title", "").strip()
                    if revised:
                        t["title"] = revised
                    kept.append(t)
                # action == "remove" → skip

        logger.info("Layer 3 judge: %d → %d topics", len(topics), len(kept))
        return kept

    # ── Layer 5: Cross-chapter embedding clustering ────────────

    def _cluster_similar_topics(
        self, topics: list[dict[str, Any]],
    ) -> list[list[dict[str, Any]]]:
        """Layer 5a: cluster topics by title embedding similarity."""
        if len(topics) <= 1:
            return [[t] for t in topics]

        titles = [t.get("title", "") for t in topics]

        # Try to get embeddings (batch to stay within API limits)
        try:
            ef = get_embedding_fn()
            embeddings: list[list[float]] = []
            batch_size = 30
            for i in range(0, len(titles), batch_size):
                batch = titles[i:i + batch_size]
                embeddings.extend(ef(batch))
        except Exception as exc:
            logger.warning("Layer 5: embedding failed, skipping clustering: %s", exc)
            return [[t] for t in topics]

        if not embeddings or len(embeddings) != len(topics):
            return [[t] for t in topics]

        # Compute cosine similarity matrix
        n = len(embeddings)
        sim_matrix: list[list[float]] = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                sim = self._cosine_similarity(embeddings[i], embeddings[j])
                sim_matrix[i][j] = sim
                sim_matrix[j][i] = sim
            sim_matrix[i][i] = 1.0

        # Greedy clustering: threshold 0.82
        assigned: set[int] = set()
        clusters: list[list[int]] = []

        for i in range(n):
            if i in assigned:
                continue
            cluster = [i]
            assigned.add(i)
            for j in range(i + 1, n):
                if j in assigned:
                    continue
                # Check similarity against all members in current cluster
                if all(sim_matrix[j][k] > 0.82 for k in cluster):
                    cluster.append(j)
                    assigned.add(j)
            clusters.append(cluster)

        return [[topics[idx] for idx in cluster] for cluster in clusters]

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    async def _global_consistency_check(
        self,
        all_topics: list[dict[str, Any]],
        course_name: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Layer 5b: review clustered topics for merge/hierarchy/keep_all."""
        clusters = self._cluster_similar_topics(all_topics)

        kept: list[dict[str, Any]] = []
        extra_relationships: list[dict[str, Any]] = []

        # Separate single-element clusters (no review needed)
        multi_clusters: list[list[dict[str, Any]]] = []
        for cluster in clusters:
            if len(cluster) == 1:
                kept.append(cluster[0])
            else:
                multi_clusters.append(cluster)

        if not multi_clusters:
            return kept, extra_relationships

        # Process multi-element clusters in batches of 5
        batch_size = 5
        for i in range(0, len(multi_clusters), batch_size):
            batch = multi_clusters[i:i + batch_size]
            cluster_data = []
            for ci, cluster in enumerate(batch):
                items = [{"id": t["topic_id"], "title": t.get("title", ""),
                          "chapter": t.get("chapter_number", 0)} for t in cluster]
                cluster_data.append({"cluster_index": ci, "topics": items})

            prompt = ChatPromptTemplate.from_messages([
                ("system", "你是一位课程知识体系整合专家。"),
                ("human", (
                    "课程：{course_name}\n\n"
                    "以下是若干组语义相似的知识点聚类，请对每个聚类判断：\n"
                    '- "merge": 合并为一个知识点（选择最佳标题的topic id作为保留项）\n'
                    '- "hierarchy": 建立层次关系（选一个作为上位概念，其余为下位概念）\n'
                    '- "keep_all": 全部保留（虽然相似但各自独立）\n\n'
                    "聚类数据：\n{cluster_data}\n\n"
                    "对每个聚类输出：\n"
                    '{{"cluster_index": 0, "action": "merge", "keep_id": "...", "remove_ids": [...]}}\n'
                    '{{"cluster_index": 1, "action": "hierarchy", "parent_id": "...", "child_ids": [...]}}\n'
                    '{{"cluster_index": 2, "action": "keep_all"}}\n\n'
                    "输出 JSON 数组。只输出 JSON，不要其他文字。"
                )),
            ])

            msg = await self.llm.ainvoke(
                prompt.format_messages(
                    course_name=course_name,
                    cluster_data=json.dumps(cluster_data, ensure_ascii=False, indent=2),
                ),
            )
            await asyncio.sleep(0.1)

            decisions = self._parse_json(msg.content)
            decision_map: dict[int, dict[str, Any]] = {}
            for d in decisions:
                if isinstance(d, dict) and "cluster_index" in d:
                    decision_map[d["cluster_index"]] = d

            for ci, cluster in enumerate(batch):
                decision = decision_map.get(ci)
                if not decision:
                    # Default: keep all
                    kept.extend(cluster)
                    continue

                action = decision.get("action", "keep_all")
                topic_map = {t["topic_id"]: t for t in cluster}

                if action == "merge":
                    keep_id = decision.get("keep_id", "")
                    if keep_id in topic_map:
                        kept.append(topic_map[keep_id])
                    else:
                        kept.append(cluster[0])  # fallback
                elif action == "hierarchy":
                    parent_id = decision.get("parent_id", "")
                    child_ids = decision.get("child_ids", [])
                    # Keep all but record CONTAINS relationships
                    kept.extend(cluster)
                    for cid in child_ids:
                        if parent_id and cid and parent_id in topic_map and cid in topic_map:
                            extra_relationships.append({
                                "from_id": parent_id,
                                "to_id": cid,
                                "relation": "CONTAINS",
                                "reason": "hierarchy from consistency check",
                            })
                else:
                    kept.extend(cluster)

        logger.info(
            "Layer 5: %d → %d topics, %d extra relationships",
            len(all_topics), len(kept), len(extra_relationships),
        )
        return kept, extra_relationships

    # ── Layer 7: Graph structure validation ─────────────────────

    async def _validate_graph_structure(self, course_id: str) -> dict[str, Any]:
        """Layer 7: validate the graph structure after saving to Neo4j."""
        from src.db.neo4j_client import execute_query

        report: dict[str, Any] = {"issues": [], "stats": {}}

        # 1. Count topics and relationships
        records = await execute_query(
            "MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic) RETURN count(t) AS cnt",
            {"cid": course_id},
        )
        topic_count = records[0]["cnt"] if records else 0
        report["stats"]["topic_count"] = topic_count

        records = await execute_query(
            """
            MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
            OPTIONAL MATCH (t)-[r]->(:Topic)
            RETURN count(r) AS cnt
            """,
            {"cid": course_id},
        )
        rel_count = records[0]["cnt"] if records else 0
        report["stats"]["relationship_count"] = rel_count

        # Average difficulty
        records = await execute_query(
            """
            MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
            RETURN avg(t.difficulty) AS avg_diff
            """,
            {"cid": course_id},
        )
        avg_diff = records[0]["avg_diff"] if records and records[0]["avg_diff"] else 0
        report["stats"]["avg_difficulty"] = round(float(avg_diff), 2)

        # Relation density
        density = rel_count / topic_count if topic_count > 0 else 0
        report["stats"]["relation_density"] = round(density, 2)

        if density < 1.0 and topic_count > 0:
            report["issues"].append({
                "severity": "info",
                "type": "low_relation_density",
                "message": f"Relation density {density:.2f} < 1.0, graph may be sparse",
            })

        # 2. Orphan nodes (no relationships at all)
        records = await execute_query(
            """
            MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
            WHERE NOT (t)-[]-(:Topic)
            RETURN t.topic_id AS tid, t.title AS title
            """,
            {"cid": course_id},
        )
        if records:
            report["issues"].append({
                "severity": "warning",
                "type": "orphan_nodes",
                "message": f"{len(records)} orphan topic(s) with no relationships",
                "topic_ids": [r["tid"] for r in records],
            })

        # 3. PREREQUISITE cycle detection
        records = await execute_query(
            """
            MATCH path = (t:Topic)-[:PREREQUISITE*2..5]->(t)
            WHERE EXISTS {
                MATCH (c:Course {course_id: $cid})-[:COVERS]->(t)
            }
            RETURN t.topic_id AS tid, t.title AS title
            LIMIT 10
            """,
            {"cid": course_id},
        )
        if records:
            report["issues"].append({
                "severity": "error",
                "type": "prerequisite_cycle",
                "message": f"PREREQUISITE cycle detected involving {len(records)} topic(s)",
                "topic_ids": [r["tid"] for r in records],
            })

        # 4. Backward prerequisite (later chapter → earlier chapter)
        records = await execute_query(
            """
            MATCH (a:Topic)-[:PREREQUISITE]->(b:Topic)
            WHERE EXISTS {
                MATCH (c:Course {course_id: $cid})-[:COVERS]->(a)
            }
            AND EXISTS {
                MATCH (c:Course {course_id: $cid})-[:COVERS]->(b)
            }
            AND a.chapter_number < b.chapter_number
            RETURN a.topic_id AS from_id, a.title AS from_title,
                   b.topic_id AS to_id, b.title AS to_title,
                   a.chapter_number AS from_ch, b.chapter_number AS to_ch
            """,
            {"cid": course_id},
        )
        if records:
            report["issues"].append({
                "severity": "warning",
                "type": "backward_prerequisite",
                "message": f"{len(records)} prerequisite(s) point from earlier to later chapters",
            })

        # Log the report
        for issue in report["issues"]:
            log_fn = logger.error if issue["severity"] == "error" else (
                logger.warning if issue["severity"] == "warning" else logger.info
            )
            log_fn("Layer 7 [%s]: %s", issue["type"], issue["message"])

        logger.info("Layer 7 stats: %s", report["stats"])
        return report

    # ── Relationship inference ──────────────────────────────────

    async def _infer_relationships_batched(
        self, all_topics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Infer relationships between knowledge points, batching if needed."""
        if len(all_topics) <= 30:
            return await self._infer_relationships_single(all_topics)

        # Split into batches, infer within each, then cross-batch for core topics
        batch_size = 25
        batches = [all_topics[i:i + batch_size] for i in range(0, len(all_topics), batch_size)]

        batch_results = await asyncio.gather(*[self._infer_relationships_single(b) for b in batches])
        all_rels: list[dict[str, Any]] = [r for result in batch_results for r in result]

        # Cross-batch: pick first topic from each batch
        if len(batches) > 1:
            core_topics = [b[0] for b in batches if b]
            cross_rels = await self._infer_relationships_single(core_topics)
            all_rels.extend(cross_rels)

        return all_rels

    async def _infer_relationships_single(
        self, topics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Infer relationships for a batch of knowledge points."""
        if len(topics) < 2:
            return []

        topic_list = "\n".join(
            f"- {t['topic_id']}: {t['title']}" for t in topics
        )

        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a knowledge relationship analyzer."),
            ("human", (
                "Knowledge points:\n{topic_list}\n\n"
                "Identify important relationships between these knowledge points.\n"
                "For each relationship:\n"
                "- from_id: source topic_id\n"
                "- to_id: target topic_id\n"
                "- relation: one of [PREREQUISITE, KNOWLEDGE_LINK, EXTENDS, CONTRASTS]\n"
                "- reason: brief explanation\n\n"
                "Output ONLY a JSON array. No markdown."
            )),
        ])

        msg = await self.llm.ainvoke(
            prompt.format_messages(topic_list=topic_list),
        )
        await asyncio.sleep(0.1)

        rels = self._parse_json(msg.content)
        valid_ids = {t["topic_id"] for t in topics}
        return [
            r for r in rels
            if isinstance(r, dict)
            and r.get("from_id") in valid_ids
            and r.get("to_id") in valid_ids
        ]

    # ── Persistence ─────────────────────────────────────────────

    async def _save_to_neo4j(
        self,
        course_id: str,
        course_name: str,
        chapters: list[dict[str, Any]],
        topics: list[dict[str, Any]],
        relationships: list[dict[str, Any]],
    ) -> None:
        """Save knowledge graph to Neo4j (clear old graph first)."""
        # Clear old KG for this course
        await execute_write(
            """
            MATCH (c:Course {course_id: $cid})-[:COVERS]->(t:Topic)
            OPTIONAL MATCH (t)-[r]-()
            DELETE r, t
            """,
            {"cid": course_id},
        )

        # Create/update course node
        await execute_write(
            """
            MERGE (c:Course {course_id: $cid})
            SET c.course_name = $name, c.updated_at = datetime()
            """,
            {"cid": course_id, "name": course_name},
        )

        # Create topic nodes + COVERS relationships (parallel with semaphore)
        neo4j_sem = asyncio.Semaphore(self.CONCURRENT_NEO4J)

        async def create_topic(topic: dict[str, Any]) -> None:
            async with neo4j_sem:
                await execute_write(
                    """
                    MERGE (t:Topic {topic_id: $tid})
                    SET t.title = $title,
                        t.description = $desc,
                        t.keywords = $kw,
                        t.difficulty = $diff,
                        t.bloom_level = $bloom,
                        t.chapter_number = $ch_num,
                        t.chapter_title = $ch_title
                    WITH t
                    MATCH (c:Course {course_id: $cid})
                    MERGE (c)-[:COVERS]->(t)
                    """,
                    {
                        "tid": topic["topic_id"],
                        "title": topic.get("title", ""),
                        "desc": topic.get("description", ""),
                        "kw": topic.get("keywords", []),
                        "diff": topic.get("difficulty", 3),
                        "bloom": topic.get("bloom_level", "understand"),
                        "ch_num": topic.get("chapter_number", 0),
                        "ch_title": topic.get("chapter_title", ""),
                        "cid": course_id,
                    },
                )

        await asyncio.gather(*[create_topic(t) for t in topics])

        # Create relationships between topics (parallel with semaphore)
        async def create_relationship(rel: dict[str, Any]) -> None:
            async with neo4j_sem:
                rel_type = rel.get("relation", "KNOWLEDGE_LINK")
                rel_type = re.sub(r"[^A-Z_]", "_", rel_type.upper())
                await execute_write(
                    f"""
                    MATCH (a:Topic {{topic_id: $fid}})
                    MATCH (b:Topic {{topic_id: $tid}})
                    MERGE (a)-[:{rel_type} {{reason: $reason}}]->(b)
                    """,
                    {
                        "fid": rel["from_id"],
                        "tid": rel["to_id"],
                        "reason": rel.get("reason", ""),
                    },
                )

        await asyncio.gather(*[create_relationship(r) for r in relationships])

        logger.info(
            "Saved KG to Neo4j: %d topics, %d relationships for course %s",
            len(topics), len(relationships), course_id,
        )

    async def _save_to_chroma(
        self, course_id: str, topics: list[dict[str, Any]],
    ) -> None:
        """Save knowledge points to ChromaDB knowledge_topics collection."""
        collection = get_collection(KNOWLEDGE_TOPICS)

        # Deduplicate by topic_id (LLM may generate collisions across chapters)
        dedup: dict[str, tuple[str, dict[str, Any]]] = {}
        for topic in topics:
            tid = topic["topic_id"]
            embed_text = (
                f"{topic.get('title', '')}. "
                f"{topic.get('description', '')}. "
                f"Keywords: {', '.join(topic.get('keywords', []))}"
            )
            meta = {
                "course_id": course_id,
                "chapter_number": topic.get("chapter_number", 0),
                "difficulty": topic.get("difficulty", 3),
                "title": topic.get("title", ""),
            }
            if tid in dedup:
                # Append chapter number to make ID unique
                tid = f"{tid}_{topic.get('chapter_number', 0)}"
                topic["topic_id"] = tid
            dedup[tid] = (embed_text, meta)

        if dedup:
            ids = list(dedup.keys())
            documents = [v[0] for v in dedup.values()]
            metadatas = [v[1] for v in dedup.values()]
            # Batch upsert to respect embedding API limits (max 32 per request)
            batch_size = 32
            for i in range(0, len(ids), batch_size):
                collection.upsert(
                    ids=ids[i:i + batch_size],
                    documents=documents[i:i + batch_size],
                    metadatas=metadatas[i:i + batch_size],
                )

        logger.info("Saved %d topics to ChromaDB for course %s", len(topics), course_id)

    # ── JSON parsing utility ────────────────────────────────────

    def _parse_json(self, text: str) -> list[Any]:
        """Parse JSON array from LLM output with 4-layer fallback."""
        if not text:
            return []

        # Layer 1: direct parse
        try:
            result = json.loads(text.strip())
            if isinstance(result, list):
                return result
        except json.JSONDecodeError:
            pass

        # Layer 2: extract [...] pattern
        match = re.search(r"\[[\s\S]*\]", text)
        if match:
            try:
                result = json.loads(match.group())
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        # Layer 3: markdown fence
        fence_match = re.search(r"```(?:json)?\s*\n?([\s\S]*?)```", text)
        if fence_match:
            try:
                result = json.loads(fence_match.group(1).strip())
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        # Layer 4: give up
        logger.warning("Failed to parse JSON from LLM output: %s...", text[:200])
        return []
