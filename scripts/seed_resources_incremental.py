"""Incrementally add new resources to MongoDB + Neo4j (skip existing).

Safe to run multiple times — checks resource_id before inserting.
"""

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.mongodb import (  # noqa: E402
    MongoRepository,
    close_mongodb,
    init_mongodb,
)
from src.db.neo4j_client import (  # noqa: E402
    close_neo4j,
    execute_query,
    execute_write,
    init_neo4j,
)

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "seed" / "seed_data.json"


def load_seed() -> dict:
    """Load seed data JSON."""
    with open(SEED_FILE, encoding="utf-8") as f:
        return json.load(f)


async def sync_resources_mongodb(data: dict) -> int:
    """Insert resources not yet in MongoDB. Returns count of new inserts."""
    repo = MongoRepository("resource_contents")
    now = datetime.now(timezone.utc)
    course_id = data["courses"][0]["course_id"]
    inserted = 0

    for r in data["resources"]:
        existing = await repo.find_one({"resource_id": r["resource_id"]})
        if existing:
            continue
        doc = {
            "resource_id": r["resource_id"],
            "resource_type": r["resource_type"],
            "file_path": f"/data/resources/{r['resource_id']}.{r['format']}",
            "metadata": {
                "title": r["title"],
                "description": r["description"],
                "course_id": course_id,
                "chapter": r["chapter"],
                "knowledge_points": r["knowledge_points"],
                "difficulty": r["difficulty"],
                "format": r["format"],
                "source": r["source"],
                "upload_time": now,
                "usage_count": 0,
                "rating": r["rating"],
            },
        }
        await repo.insert_one(doc)
        inserted += 1

    return inserted


async def sync_resources_neo4j(data: dict) -> int:
    """MERGE resource nodes and relationships in Neo4j. Returns new node count."""
    course_id = data["courses"][0]["course_id"]

    # Count before
    before = await execute_query("MATCH (r:Resource) RETURN count(r) AS cnt", {})
    before_cnt = before[0]["cnt"] if before else 0

    for r in data["resources"]:
        await execute_write(
            """
            MERGE (r:Resource {resource_id: $resource_id})
            SET r.type = $type,
                r.format = $format,
                r.source = $source,
                r.rating = $rating,
                r.usage_count = 0
            """,
            {
                "resource_id": r["resource_id"],
                "type": r["resource_type"],
                "format": r["format"],
                "source": r["source"],
                "rating": r["rating"],
            },
        )

        # Topic -[:RELATED_RESOURCE]-> Resource
        for kp_id in r["knowledge_points"]:
            await execute_write(
                """
                MATCH (t:Topic {topic_id: $topic_id})
                MATCH (res:Resource {resource_id: $resource_id})
                MERGE (t)-[rel:RELATED_RESOURCE]->(res)
                SET rel.relevance_score = 5,
                    rel.usage_scenario = $scenario
                """,
                {
                    "topic_id": kp_id,
                    "resource_id": r["resource_id"],
                    "scenario": "课堂教学",
                },
            )

    # Count after
    after = await execute_query("MATCH (r:Resource) RETURN count(r) AS cnt", {})
    after_cnt = after[0]["cnt"] if after else 0

    return after_cnt - before_cnt


async def main() -> None:
    """Incrementally sync resources."""
    data = load_seed()
    total_resources = len(data["resources"])
    print(f"Seed file has {total_resources} resources\n")

    await init_mongodb()
    await init_neo4j()

    mongo_new = await sync_resources_mongodb(data)
    print(f"MongoDB: {mongo_new} new resources inserted (skipped {total_resources - mongo_new} existing)")

    neo4j_new = await sync_resources_neo4j(data)
    print(f"Neo4j: {neo4j_new} new Resource nodes created (MERGE is idempotent)")

    await close_mongodb()
    await close_neo4j()
    print("\n=== Resource sync complete! ===")


if __name__ == "__main__":
    asyncio.run(main())
