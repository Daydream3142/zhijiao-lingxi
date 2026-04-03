"""Initialize course resources: migrate directory structure, build knowledge graph, index resources.

Usage:
    poetry run python scripts/init_course_resources.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time

# Ensure project root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

COURSE_ID = "CRS001"
COURSE_NAME = "工程师职业素养"


def migrate_directory_structure() -> None:
    """Move CRS001/ into courses/CRS001/ and rename textbooks -> textbook."""
    settings = get_settings()
    old_root = os.path.join(settings.data_root, COURSE_ID)
    new_root = settings.get_course_dir(COURSE_ID)

    if os.path.exists(old_root) and not os.path.exists(new_root):
        print(f"[migrate] Moving {old_root} -> {new_root}")
        os.makedirs(os.path.dirname(new_root), exist_ok=True)
        shutil.move(old_root, new_root)
    elif os.path.exists(old_root) and os.path.exists(new_root):
        # Merge: move contents from old into new
        print(f"[migrate] Merging {old_root} into {new_root}")
        for item in os.listdir(old_root):
            src = os.path.join(old_root, item)
            dst = os.path.join(new_root, item)
            if not os.path.exists(dst):
                shutil.move(src, dst)
        # Remove old dir if empty
        if not os.listdir(old_root):
            os.rmdir(old_root)
    else:
        print(f"[migrate] Already at correct path: {new_root}")

    # Rename textbooks/ -> textbook/ (singular)
    textbooks_dir = os.path.join(new_root, "textbooks")
    textbook_dir = os.path.join(new_root, "textbook")
    if os.path.exists(textbooks_dir) and not os.path.exists(textbook_dir):
        print(f"[migrate] Renaming textbooks/ -> textbook/")
        shutil.move(textbooks_dir, textbook_dir)
    elif os.path.exists(textbooks_dir) and os.path.exists(textbook_dir):
        # Merge contents
        for item in os.listdir(textbooks_dir):
            src = os.path.join(textbooks_dir, item)
            dst = os.path.join(textbook_dir, item)
            if not os.path.exists(dst):
                shutil.move(src, dst)
        if not os.listdir(textbooks_dir):
            os.rmdir(textbooks_dir)

    # Ensure all expected subdirectories exist
    settings.ensure_course_directories(COURSE_ID)
    print("[migrate] Directory structure ready.")


async def build_knowledge_graph() -> dict[str, int]:
    """Build knowledge graph from textbook PDF."""
    settings = get_settings()
    textbook_dir = settings.get_course_textbook_dir(COURSE_ID)

    # Find PDF in textbook dir
    pdf_files = [f for f in os.listdir(textbook_dir) if f.lower().endswith(".pdf")]
    if not pdf_files:
        print("[kg] No PDF textbook found in", textbook_dir)
        return {"chapters": 0, "topics": 0, "relationships": 0}

    pdf_path = os.path.join(textbook_dir, pdf_files[0])
    print(f"[kg] Building knowledge graph from: {pdf_files[0]}")

    from src.services.knowledge_graph_builder import KnowledgeGraphBuilder

    builder = KnowledgeGraphBuilder()

    async def progress(msg: str) -> None:
        print(f"  [kg] {msg}")

    # Allow forcing rebuild via command-line flag
    force_rebuild = "--rebuild" in sys.argv
    result = await builder.build_from_file(
        file_path=pdf_path,
        file_type="pdf",
        course_id=COURSE_ID,
        course_name=COURSE_NAME,
        progress_callback=progress,
        merge_mode="rebuild" if force_rebuild else "auto",
    )

    print(f"[kg] Done: {result}")
    return result


async def index_resources() -> dict[str, int]:
    """Scan and index PPT resources."""
    from src.services.resource_scanner import ResourceScanner

    print(f"[resources] Scanning resources for {COURSE_ID}...")
    scanner = ResourceScanner()
    stats = await scanner.scan_and_index(course_id=COURSE_ID)

    print(f"[resources] Scan results: scanned={stats['scanned']} new={stats['new']} "
          f"skipped={stats['skipped']} failed={stats['failed']}")
    for detail in stats.get("details", []):
        status = detail.get("status", "?")
        fname = detail.get("file", "?")
        extra = f" chunks={detail.get('chunks', 0)} linked={detail.get('linked_topics', 0)}" if status == "ok" else f" error={detail.get('error', '')}"
        print(f"  [{status}] {fname}{extra}")

    return {"new": stats["new"], "skipped": stats["skipped"], "failed": stats["failed"]}


async def clear_old_data() -> None:
    """Clear old resource_contents and ChromaDB chunks for CRS001 so re-scan works."""
    from src.db.mongodb import get_mongo_db
    from src.db.chroma import get_collection, TEACHING_RESOURCES

    # Clear MongoDB resource_contents for this course
    db = get_mongo_db()
    result = await db.resource_contents.delete_many({"course_id": COURSE_ID})
    print(f"  [clear] Deleted {result.deleted_count} MongoDB resource_contents docs")

    # Clear ChromaDB teaching_resources chunks for this course
    collection = get_collection(TEACHING_RESOURCES)
    existing = collection.get(where={"course_id": COURSE_ID})
    if existing["ids"]:
        collection.delete(ids=existing["ids"])
        print(f"  [clear] Deleted {len(existing['ids'])} ChromaDB chunks")
    else:
        print("  [clear] No existing ChromaDB chunks to clear")


async def main() -> None:
    """Run all initialization steps."""
    print("=" * 60)
    print("智教灵犀 — 课程资源初始化")
    print("=" * 60)

    # Step 1: Migrate directory structure
    print("\n--- Step 1: Migrate directory structure ---")
    migrate_directory_structure()

    # Step 2: Initialize database connections
    print("\n--- Step 2: Initialize connections ---")
    from src.db.neo4j_client import close_neo4j, init_neo4j
    from src.db.mongodb import close_mongodb, init_mongodb
    from src.db.chroma import init_chroma, close_chroma

    await init_neo4j()
    print("  Neo4j connected")
    await init_mongodb()
    print("  MongoDB connected")
    init_chroma()
    print("  ChromaDB initialized")

    try:
        # Step 3: Clear old data for clean re-initialization
        print("\n--- Step 3: Clear old data ---")
        await clear_old_data()

        # Step 4: Build knowledge graph from textbook
        print("\n--- Step 4: Build knowledge graph ---")
        t0 = time.time()
        kg_stats = await build_knowledge_graph()
        print(f"  知识图谱耗时: {time.time() - t0:.1f}s")

        # Step 5: Index resource files (PPTs etc.)
        print("\n--- Step 5: Index resources ---")
        t1 = time.time()
        res_stats = await index_resources()
        print(f"  资源索引耗时: {time.time() - t1:.1f}s")

        # Summary
        print("\n" + "=" * 60)
        print("初始化完成!")
        print(f"  知识图谱: {kg_stats.get('chapters', 0)} 章, "
              f"{kg_stats.get('topics', 0)} 知识点, "
              f"{kg_stats.get('relationships', 0)} 关系")
        print(f"  资源索引: {res_stats.get('new', 0)} 新增, "
              f"{res_stats.get('skipped', 0)} 跳过, "
              f"{res_stats.get('failed', 0)} 失败")
        print("=" * 60)

    finally:
        # Step 6: Close connections
        await close_neo4j()
        await close_mongodb()
        close_chroma()
        print("Connections closed.")


if __name__ == "__main__":
    asyncio.run(main())
