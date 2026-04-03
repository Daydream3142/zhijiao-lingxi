"""Clean up seed placeholder resources and re-scan real files.

Steps:
1. Delete MongoDB resource_contents where resource_id starts with 'RES0' (seed data)
2. Delete corresponding Neo4j Resource nodes and relationships
3. Re-scan real files via ResourceScanner.scan_and_index()
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.mongodb import close_mongodb, get_mongo_db, init_mongodb  # noqa: E402
from src.db.neo4j_client import (  # noqa: E402
    close_neo4j,
    execute_query,
    execute_write,
    init_neo4j,
)
from src.utils.logger import get_logger  # noqa: E402

logger = get_logger(__name__)


async def cleanup_seed_mongodb() -> int:
    """Delete seed resources (RES0*) from MongoDB."""
    db = get_mongo_db()
    result = await db["resource_contents"].delete_many(
        {"resource_id": {"$regex": "^RES0"}},
    )
    return result.deleted_count


async def cleanup_seed_neo4j() -> int:
    """Delete seed Resource nodes (RES0*) and their relationships from Neo4j."""
    count_result = await execute_query(
        "MATCH (r:Resource) WHERE r.resource_id STARTS WITH 'RES0' RETURN count(r) AS cnt",
        {},
    )
    cnt = count_result[0]["cnt"] if count_result else 0

    await execute_write(
        "MATCH (r:Resource) WHERE r.resource_id STARTS WITH 'RES0' DETACH DELETE r",
        {},
    )
    return cnt


async def rescan_real_files() -> dict:
    """Scan real course resource files and index them."""
    from src.services.resource_scanner import ResourceScanner

    scanner = ResourceScanner()
    stats = await scanner.scan_and_index()
    return stats


async def main() -> None:
    """Run cleanup + rescan."""
    await init_mongodb()
    await init_neo4j()

    print("=== Step 1: Clean up seed resources from MongoDB ===")
    mongo_deleted = await cleanup_seed_mongodb()
    print(f"  Deleted {mongo_deleted} seed documents from MongoDB")

    print("\n=== Step 2: Clean up seed resources from Neo4j ===")
    neo4j_deleted = await cleanup_seed_neo4j()
    print(f"  Deleted {neo4j_deleted} seed Resource nodes from Neo4j")

    print("\n=== Step 3: Re-scan real resource files ===")
    stats = await rescan_real_files()
    print(f"  Scanned: {stats['scanned']}")
    print(f"  New indexed: {stats['new']}")
    print(f"  Skipped (already indexed): {stats['skipped']}")
    print(f"  Failed: {stats['failed']}")
    if stats.get("details"):
        print("\n  Details:")
        for d in stats["details"]:
            print(f"    - {d['file']}: {d['status']}"
                  + (f" ({d.get('chunks', 0)} chunks, {d.get('linked_topics', 0)} topics linked)"
                     if d["status"] == "ok" else f" ({d.get('error', '')})"))

    await close_mongodb()
    await close_neo4j()
    print("\n=== Migration complete! ===")


if __name__ == "__main__":
    asyncio.run(main())
