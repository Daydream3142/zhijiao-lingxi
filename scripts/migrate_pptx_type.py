"""Migrate resource_type 'pptx' → 'ppt' across MongoDB, Neo4j, and ChromaDB.

Usage:
    poetry run python scripts/migrate_pptx_type.py
"""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


async def main() -> None:
    from src.db.chroma import TEACHING_RESOURCES, close_chroma, get_collection, init_chroma
    from src.db.mongodb import close_mongodb, init_mongodb
    from src.db.neo4j_client import close_neo4j, execute_write, init_neo4j

    init_chroma()
    await init_mongodb()
    await init_neo4j()

    # 1. MongoDB
    from src.db.mongodb import get_mongo_db

    db = get_mongo_db()
    result = await db["resource_contents"].update_many(
        {"resource_type": "pptx"},
        {"$set": {"resource_type": "ppt"}},
    )
    print(f"[MongoDB] Updated {result.modified_count} documents (pptx → ppt)")

    # 2. Neo4j
    try:
        await execute_write(
            "MATCH (r:Resource) WHERE r.type = 'pptx' SET r.type = 'ppt' RETURN count(r) AS cnt",
            {},
        )
        print("[Neo4j] Updated Resource nodes (pptx → ppt)")
    except Exception as e:
        print(f"[Neo4j] Error: {e}")

    # 3. ChromaDB — get, filter, delete, re-upsert with fixed metadata
    try:
        collection = get_collection(TEACHING_RESOURCES)
        all_data = collection.get(
            where={"resource_type": "pptx"},
            include=["documents", "metadatas", "embeddings"],
        )
        ids = all_data["ids"]
        if ids:
            documents = all_data.get("documents") or []
            metadatas = all_data.get("metadatas") or []
            raw_embeddings = all_data.get("embeddings")

            # Fix metadata
            for meta in metadatas:
                if meta.get("resource_type") == "pptx":
                    meta["resource_type"] = "ppt"

            # Delete old entries
            collection.delete(ids=ids)

            # Re-upsert with corrected metadata (reuse existing embeddings if available)
            try:
                # raw_embeddings may be numpy array or list or None
                emb_list = list(raw_embeddings) if raw_embeddings is not None else []
            except (TypeError, ValueError):
                emb_list = []

            if emb_list:
                collection.upsert(ids=ids, documents=documents, metadatas=metadatas, embeddings=emb_list)
            else:
                collection.upsert(ids=ids, documents=documents, metadatas=metadatas)

            print(f"[ChromaDB] Updated {len(ids)} chunks (pptx → ppt)")
        else:
            print("[ChromaDB] No pptx chunks found")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[ChromaDB] Error: {e}")

    close_chroma()
    await close_neo4j()
    await close_mongodb()
    print("[done] Migration complete.")


if __name__ == "__main__":
    asyncio.run(main())
