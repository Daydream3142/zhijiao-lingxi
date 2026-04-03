"""Resource auto-scan service.

Scans course directory structures, discovers unindexed files,
performs text extraction + indexing, and links to knowledge graph.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from src.config.settings import get_settings
from src.db.mongodb import get_mongo_db
from src.utils.logger import get_logger
from src.utils.text_extractor import extract_text_from_file

logger = get_logger(__name__)

TYPE_MAP: dict[str, tuple[str, str]] = {
    "pdf": ("document", "documents"),
    "docx": ("document", "documents"),
    "doc": ("document", "documents"),
    "txt": ("document", "documents"),
    "pptx": ("ppt", "ppt"),
    "mp4": ("video", "videos"),
    "avi": ("video", "videos"),
    "mov": ("video", "videos"),
    "mp3": ("audio", "audio"),
    "wav": ("audio", "audio"),
    "m4a": ("audio", "audio"),
    "jpg": ("image", "images"),
    "jpeg": ("image", "images"),
    "png": ("image", "images"),
}


class ResourceScanner:
    """Scans course resource directories and indexes new files."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def scan_and_index(
        self, course_id: str = "", since_hours: int = 0,
    ) -> dict[str, Any]:
        """Scan resource directories and index newly discovered files.

        Args:
            course_id: Specific course to scan. Empty = scan all courses + shared.
            since_hours: Only scan files modified within N hours (0 = full scan).

        Returns:
            Stats dict with scanned/new/skipped/failed counts.
        """
        stats: dict[str, Any] = {
            "scanned": 0, "new": 0, "skipped": 0, "failed": 0, "details": [],
        }

        targets = self._get_scan_targets(course_id)
        for target_cid, resource_dir in targets:
            await self._scan_directory(target_cid, resource_dir, since_hours, stats)

        # Also scan textbook directories
        textbook_targets = self._get_textbook_targets(course_id)
        for target_cid, textbook_dir in textbook_targets:
            await self._scan_textbook_directory(target_cid, textbook_dir, since_hours, stats)

        logger.info(
            "Scan complete: scanned=%d new=%d skipped=%d failed=%d",
            stats["scanned"], stats["new"], stats["skipped"], stats["failed"],
        )
        return stats

    def _get_scan_targets(self, course_id: str) -> list[tuple[str, str]]:
        """Get list of (course_id, resource_dir) to scan."""
        targets: list[tuple[str, str]] = []

        if course_id:
            res_dir = self.settings.get_course_resource_dir(course_id)
            if os.path.exists(res_dir):
                targets.append((course_id, res_dir))
        else:
            courses_root = self.settings.COURSES_DIR
            if os.path.exists(courses_root):
                for item in os.listdir(courses_root):
                    item_path = os.path.join(courses_root, item)
                    if os.path.isdir(item_path):
                        res_dir = os.path.join(item_path, "resources")
                        if os.path.exists(res_dir):
                            cid = "shared" if item == "shared" else item
                            targets.append((cid, res_dir))

        return targets

    def _get_textbook_targets(self, course_id: str) -> list[tuple[str, str]]:
        """Get list of (course_id, textbook_dir) to scan."""
        targets: list[tuple[str, str]] = []

        if course_id:
            tb_dir = self.settings.get_course_textbook_dir(course_id)
            if os.path.exists(tb_dir):
                targets.append((course_id, tb_dir))
        else:
            courses_root = self.settings.COURSES_DIR
            if os.path.exists(courses_root):
                for item in os.listdir(courses_root):
                    item_path = os.path.join(courses_root, item)
                    if os.path.isdir(item_path) and item != "shared":
                        tb_dir = os.path.join(item_path, "textbook")
                        if os.path.exists(tb_dir):
                            targets.append((item, tb_dir))

        return targets

    async def _scan_textbook_directory(
        self,
        course_id: str,
        textbook_dir: str,
        since_hours: int,
        stats: dict[str, Any],
    ) -> None:
        """Scan a flat textbook directory (no subdirectories)."""
        db = get_mongo_db()
        cutoff = time.time() - since_hours * 3600 if since_hours > 0 else 0

        new_files: list[tuple[str, str, str, str]] = []

        for filename in os.listdir(textbook_dir):
            if filename.startswith("~$"):
                continue

            file_path = os.path.join(textbook_dir, filename)
            if not os.path.isfile(file_path):
                continue

            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in TYPE_MAP:
                continue

            stats["scanned"] += 1

            if cutoff > 0 and os.path.getmtime(file_path) < cutoff:
                stats["skipped"] += 1
                continue

            existing = await db["resource_contents"].find_one({"file_path": file_path})
            if existing:
                stats["skipped"] += 1
                continue

            resource_type, _ = TYPE_MAP[ext]
            new_files.append((file_path, filename, resource_type, ext))

        semaphore = asyncio.Semaphore(self.CONCURRENT_RESOURCES)

        async def index_with_limit(
            file_path: str, filename: str, resource_type: str, ext: str,
        ) -> None:
            async with semaphore:
                try:
                    result = await self._index_new_file(
                        file_path, filename, resource_type, ext, course_id,
                        source="textbook",
                    )
                    stats["new"] += 1
                    stats["details"].append({
                        "file": filename, "course_id": course_id, "status": "ok",
                        **result,
                    })
                except Exception as e:
                    stats["failed"] += 1
                    stats["details"].append({
                        "file": filename, "status": "error", "error": str(e),
                    })
                    logger.error("Failed to index textbook %s: %s", filename, e)

        await asyncio.gather(*[
            index_with_limit(fp, fn, rt, ex) for fp, fn, rt, ex in new_files
        ])

    CONCURRENT_RESOURCES = 3

    async def _scan_directory(
        self,
        course_id: str,
        resource_dir: str,
        since_hours: int,
        stats: dict[str, Any],
    ) -> None:
        """Scan a single resource directory."""
        db = get_mongo_db()
        cutoff = time.time() - since_hours * 3600 if since_hours > 0 else 0

        # Phase 1: collect files needing indexing (serial — fast, just filesystem + MongoDB checks)
        new_files: list[tuple[str, str, str, str]] = []

        for subdir in os.listdir(resource_dir):
            dir_path = os.path.join(resource_dir, subdir)
            if not os.path.isdir(dir_path):
                continue

            for filename in os.listdir(dir_path):
                if filename.startswith("~$"):
                    continue

                file_path = os.path.join(dir_path, filename)
                if not os.path.isfile(file_path):
                    continue

                ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
                if ext not in TYPE_MAP:
                    continue

                stats["scanned"] += 1

                # Incremental filter
                if cutoff > 0 and os.path.getmtime(file_path) < cutoff:
                    stats["skipped"] += 1
                    continue

                # Check if already indexed in MongoDB
                existing = await db["resource_contents"].find_one({"file_path": file_path})
                if existing:
                    stats["skipped"] += 1
                    continue

                resource_type, _ = TYPE_MAP[ext]
                new_files.append((file_path, filename, resource_type, ext))

        # Phase 2: index in parallel
        semaphore = asyncio.Semaphore(self.CONCURRENT_RESOURCES)

        async def index_with_limit(
            file_path: str, filename: str, resource_type: str, ext: str,
        ) -> None:
            async with semaphore:
                try:
                    result = await self._index_new_file(
                        file_path, filename, resource_type, ext, course_id,
                    )
                    stats["new"] += 1
                    stats["details"].append({
                        "file": filename, "course_id": course_id, "status": "ok",
                        **result,
                    })
                except Exception as e:
                    stats["failed"] += 1
                    stats["details"].append({
                        "file": filename, "status": "error", "error": str(e),
                    })
                    logger.error("Failed to index %s: %s", filename, e)

        await asyncio.gather(*[
            index_with_limit(fp, fn, rt, ex) for fp, fn, rt, ex in new_files
        ])

    async def _index_new_file(
        self,
        file_path: str,
        filename: str,
        resource_type: str,
        ext: str,
        course_id: str,
        source: str = "preset",
    ) -> dict[str, Any]:
        """Index a single newly discovered file."""
        db = get_mongo_db()
        resource_id = uuid.uuid5(uuid.NAMESPACE_URL, file_path).hex[:16]
        title = filename.rsplit(".", 1)[0]

        # If filename has resource_id prefix (teacher upload), extract original title
        if "_" in title and len(title.split("_")[0]) == 16:
            resource_id = title.split("_")[0]
            title = "_".join(title.split("_")[1:])

        # Write to MongoDB
        doc = {
            "resource_id": resource_id,
            "title": title,
            "resource_type": resource_type,
            "format": ext,
            "file_path": file_path,
            "file_size": os.path.getsize(file_path),
            "source": source,
            "uploaded_by": None,
            "course_id": course_id,
            "metadata": {
                "course_id": course_id,
                "chapter": "",
                "knowledge_points": [],
                "upload_time": datetime.now(timezone.utc).isoformat(),
            },
            "indexed": False,
        }
        await db["resource_contents"].insert_one(doc)

        # Extract text and index via RAG pipeline
        chunk_count = 0
        text = extract_text_from_file(file_path, ext)
        if text.strip():
            try:
                from src.rag.indexer import index_resource
                chunk_count = await index_resource(
                    resource_id=resource_id,
                    content=text,
                    metadata={"course_id": course_id, "title": title, "resource_type": resource_type},
                )
                await db["resource_contents"].update_one(
                    {"resource_id": resource_id},
                    {"$set": {"indexed": True}},
                )
            except Exception as e:
                logger.warning("Indexing failed for %s: %s", filename, e)

        # Auto-link to knowledge graph
        linked_topics = await self._auto_link_topics(resource_id, title, resource_type, course_id)

        return {"resource_id": resource_id, "chunks": chunk_count, "linked_topics": len(linked_topics)}

    async def _auto_link_topics(
        self,
        resource_id: str,
        title: str,
        resource_type: str,
        course_id: str,
    ) -> list[str]:
        """Auto-link resource to most relevant knowledge points via ChromaDB + Neo4j."""
        try:
            from src.db.chroma import KNOWLEDGE_TOPICS, get_collection
            from src.db.neo4j_client import execute_write

            try:
                topic_collection = get_collection(KNOWLEDGE_TOPICS)
            except Exception:
                return []

            where_filter = {"course_id": course_id} if course_id and course_id != "shared" else None

            kwargs: dict[str, Any] = {
                "query_texts": [title],
                "n_results": 3,
            }
            if where_filter:
                kwargs["where"] = where_filter

            results = topic_collection.query(**kwargs)

            linked: list[str] = []
            if results and results["ids"] and results["ids"][0]:
                distances = results["distances"][0] if results.get("distances") else []
                for i, topic_id in enumerate(results["ids"][0]):
                    distance = distances[i] if i < len(distances) else 1.0
                    similarity = 1 - distance
                    if similarity > 0.5:
                        try:
                            await execute_write(
                                """
                                MATCH (t:Topic {topic_id: $tid})
                                MERGE (r:Resource {resource_id: $rid})
                                SET r.type = $rtype, r.source = 'preset'
                                MERGE (t)-[:RELATED_RESOURCE {
                                    relevance_score: $score,
                                    auto_linked: true
                                }]->(r)
                                """,
                                {
                                    "tid": topic_id,
                                    "rid": resource_id,
                                    "rtype": resource_type,
                                    "score": round(similarity * 5),
                                },
                            )
                            linked.append(topic_id)
                        except Exception as e:
                            logger.debug("Failed to link %s to %s: %s", resource_id, topic_id, e)

            return linked
        except Exception:
            return []
