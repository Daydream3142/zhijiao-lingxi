"""Migrate textbook resources: clean orphan chunks/nodes + fix missing title metadata.

Fixes the uuid5 (reindex_textbook.py) vs uuid4 (resource_scanner.py) mismatch
that created orphan ChromaDB chunks with no matching MongoDB document.

Usage:
    poetry run python scripts/migrate_textbook_resources.py
"""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


async def main() -> None:
    from src.db.chroma import TEACHING_RESOURCES, close_chroma, get_collection, init_chroma
    from src.db.mongodb import close_mongodb, get_mongo_db, init_mongodb
    from src.db.neo4j_client import close_neo4j, execute_query, execute_write, init_neo4j

    init_chroma()
    await init_mongodb()
    await init_neo4j()

    db = get_mongo_db()
    collection = get_collection(TEACHING_RESOURCES)

    # ── Step 1: Collect all valid resource_ids from MongoDB ──────────
    cursor = db["resource_contents"].find({}, {"resource_id": 1, "title": 1})
    docs = await cursor.to_list(length=10000)
    mongo_rids = {d["resource_id"] for d in docs}
    mongo_titles = {d["resource_id"]: d.get("title", "") for d in docs}
    print(f"[MongoDB] {len(mongo_rids)} resource_ids in resource_contents")

    # ── Step 2: Get all ChromaDB chunks, group by resource_id ────────
    all_data = collection.get(include=["metadatas", "documents", "embeddings"])
    all_ids = all_data["ids"]
    all_metas = all_data.get("metadatas") or [{}] * len(all_ids)
    all_docs = all_data.get("documents") or [""] * len(all_ids)
    raw_embeddings = all_data.get("embeddings")

    print(f"[ChromaDB] {len(all_ids)} total chunks in teaching_resources")

    # Group chunks by resource_id
    chunks_by_rid: dict[str, list[int]] = {}
    for i, meta in enumerate(all_metas):
        rid = meta.get("resource_id", all_ids[i].rsplit("_chunk_", 1)[0])
        chunks_by_rid.setdefault(rid, []).append(i)

    # ── Step 3: Delete orphan chunks (resource_id not in MongoDB) ────
    orphan_chunk_ids: list[str] = []
    for rid, indices in chunks_by_rid.items():
        if rid not in mongo_rids:
            for idx in indices:
                orphan_chunk_ids.append(all_ids[idx])

    if orphan_chunk_ids:
        # ChromaDB delete has a batch limit; delete in batches of 5000
        for i in range(0, len(orphan_chunk_ids), 5000):
            batch = orphan_chunk_ids[i:i + 5000]
            collection.delete(ids=batch)
        print(f"[ChromaDB] Deleted {len(orphan_chunk_ids)} orphan chunks")
    else:
        print("[ChromaDB] No orphan chunks found")

    # ── Step 4: Delete orphan Neo4j Resource nodes ───────────────────
    try:
        # Get all Resource nodes from Neo4j
        records = await execute_query(
            "MATCH (r:Resource) RETURN r.resource_id AS rid", {},
        )
        neo4j_rids = [rec["rid"] for rec in records if rec.get("rid")]

        orphan_neo4j = [
            rid for rid in neo4j_rids
            if rid not in mongo_rids and not rid.startswith("RES0")
        ]
        if orphan_neo4j:
            await execute_write(
                "UNWIND $rids AS rid MATCH (r:Resource {resource_id: rid}) DETACH DELETE r",
                {"rids": orphan_neo4j},
            )
            print(f"[Neo4j] Deleted {len(orphan_neo4j)} orphan Resource nodes")
        else:
            print("[Neo4j] No orphan Resource nodes found")
    except Exception as e:
        print(f"[Neo4j] Error cleaning orphan nodes: {e}")

    # ── Step 5: Fix chunks missing title in metadata ─────────────────
    # Re-fetch remaining chunks after orphan deletion
    remaining = collection.get(include=["metadatas", "documents", "embeddings"])
    remaining_ids = remaining["ids"]
    remaining_metas = remaining.get("metadatas") or [{}] * len(remaining_ids)
    remaining_docs = remaining.get("documents") or [""] * len(remaining_ids)
    remaining_embs = remaining.get("embeddings")

    fix_indices: list[int] = []
    for i, meta in enumerate(remaining_metas):
        rid = meta.get("resource_id", remaining_ids[i].rsplit("_chunk_", 1)[0])
        title = meta.get("title", "")
        mongo_title = mongo_titles.get(rid, "")
        if not title and mongo_title:
            fix_indices.append(i)

    if fix_indices:
        fix_ids = [remaining_ids[i] for i in fix_indices]
        fix_docs = [remaining_docs[i] for i in fix_indices]
        fix_metas = []
        for i in fix_indices:
            meta = dict(remaining_metas[i])
            rid = meta.get("resource_id", remaining_ids[i].rsplit("_chunk_", 1)[0])
            meta["title"] = mongo_titles.get(rid, "")
            fix_metas.append(meta)

        # Reuse existing embeddings if available
        try:
            fix_embs = [list(remaining_embs[i]) for i in fix_indices] if remaining_embs is not None else []
        except (TypeError, ValueError, IndexError):
            fix_embs = []

        # Delete then re-upsert
        for i in range(0, len(fix_ids), 5000):
            batch_ids = fix_ids[i:i + 5000]
            collection.delete(ids=batch_ids)

        for i in range(0, len(fix_ids), 5000):
            end = min(i + 5000, len(fix_ids))
            kwargs: dict = {
                "ids": fix_ids[i:end],
                "documents": fix_docs[i:end],
                "metadatas": fix_metas[i:end],
            }
            if fix_embs:
                kwargs["embeddings"] = fix_embs[i:end]
            collection.upsert(**kwargs)

        print(f"[ChromaDB] Fixed title metadata on {len(fix_ids)} chunks")
    else:
        print("[ChromaDB] All chunks already have title metadata")

    # ── Summary ──────────────────────────────────────────────────────
    final_count = collection.count()
    print(f"\n[verify] teaching_resources final count: {final_count} chunks")

    close_chroma()
    await close_neo4j()
    await close_mongodb()
    print("[done] Migration complete.")


if __name__ == "__main__":
    asyncio.run(main())
