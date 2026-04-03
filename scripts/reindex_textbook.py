"""Re-index textbook PDF into ChromaDB using MongoDB's existing resource_id.

Looks up the textbook record in MongoDB resource_contents to get the actual
resource_id (uuid4-based), then re-indexes the PDF into ChromaDB so that
metadata.resource_id matches MongoDB for correct RAG retrieval and resource linking.

Usage:
    poetry run python scripts/reindex_textbook.py
"""

from __future__ import annotations

import asyncio
import os
import sys

# Ensure project root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

COURSE_ID = "CRS001"


async def main() -> None:
    from src.config.settings import get_settings
    from src.db.chroma import (
        TEACHING_RESOURCES,
        close_chroma,
        get_collection,
        init_chroma,
    )
    from src.db.mongodb import close_mongodb, get_mongo_db, init_mongodb
    from src.db.neo4j_client import close_neo4j, init_neo4j

    settings = get_settings()
    init_chroma()
    await init_mongodb()
    await init_neo4j()

    # 1. Query MongoDB for the textbook's resource_id and file_path
    db = get_mongo_db()
    doc = await db["resource_contents"].find_one({"source": "textbook"})
    if not doc:
        print("[error] No textbook record found in MongoDB resource_contents")
        await close_mongodb()
        close_chroma()
        sys.exit(1)

    resource_id = doc["resource_id"]
    file_path = doc.get("file_path", "")
    title = doc.get("title", "")
    print(f"[info] Textbook from MongoDB:")
    print(f"  resource_id: {resource_id}")
    print(f"  title:       {title}")
    print(f"  file_path:   {file_path}")

    # Resolve file_path: if relative, make it relative to project root
    if file_path and not os.path.isabs(file_path):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        file_path = os.path.join(project_root, file_path)

    # Fallback: scan textbook directory if file_path is missing or doesn't exist
    if not file_path or not os.path.isfile(file_path):
        print(f"[warn] file_path not found ({file_path}), scanning textbook dir...")
        textbook_dir = settings.get_course_textbook_dir(COURSE_ID)
        pdf_files = [f for f in os.listdir(textbook_dir) if f.lower().endswith(".pdf")]
        if not pdf_files:
            print("[error] No PDF textbook found in", textbook_dir)
            await close_mongodb()
            close_chroma()
            sys.exit(1)
        file_path = os.path.join(textbook_dir, pdf_files[0])
        print(f"[info] Using: {file_path}")

    # 2. Delete any old textbook chunks from ChromaDB
    collection = get_collection(TEACHING_RESOURCES)
    for where_filter in [{"source": "textbook"}, {"resource_id": resource_id}]:
        try:
            existing = collection.get(where=where_filter)
            if existing["ids"]:
                collection.delete(ids=existing["ids"])
                print(f"[clear] Deleted {len(existing['ids'])} old chunks (filter: {where_filter})")
        except Exception:
            pass  # filter field may not exist in metadata

    # 3. Extract text from PDF
    from src.utils.text_extractor import extract_text_from_file

    print("[index] Extracting text from PDF...")
    text = extract_text_from_file(file_path, "pdf")
    if not text.strip():
        print("[error] No text extracted from textbook")
        await close_mongodb()
        close_chroma()
        sys.exit(1)
    print(f"[index] Extracted {len(text)} chars")

    # 4. Index into ChromaDB using MongoDB's resource_id
    from src.rag.indexer import index_resource

    # Check for --contextual flag
    enable_ctx = "--contextual" in sys.argv
    if enable_ctx:
        print("[index] Contextual prefix ENABLED (LLM will generate chunk context)")

    chunk_count = await index_resource(
        resource_id=resource_id,
        content=text,
        metadata={
            "course_id": COURSE_ID,
            "title": title,
            "resource_type": "document",
            "source": "textbook",
        },
        enable_contextual_prefix=enable_ctx,
    )
    print(f"[index] Indexed {chunk_count} chunks with {settings.embedding_api_model}")

    # 5. Update MongoDB: mark as indexed
    await db["resource_contents"].update_one(
        {"resource_id": resource_id},
        {"$set": {"indexed": True}},
    )
    print(f"[mongo] Set indexed=True for resource_id={resource_id}")

    # 6. Verify
    tb_chunks = collection.get(where={"resource_id": resource_id})
    total = collection.count()
    print(f"\n[verify] teaching_resources total: {total} chunks")
    print(f"[verify] textbook chunks: {len(tb_chunks['ids'])}")

    await close_mongodb()
    close_chroma()
    await close_neo4j()
    print("[done] Textbook re-indexed successfully.")


if __name__ == "__main__":
    asyncio.run(main())
