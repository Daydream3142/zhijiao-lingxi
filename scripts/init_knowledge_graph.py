"""Create Neo4j constraints and indexes for the knowledge graph."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.neo4j_client import close_neo4j, execute_write, init_neo4j  # noqa: E402

CONSTRAINTS = [
    "CREATE CONSTRAINT course_id_unique IF NOT EXISTS FOR (c:Course) REQUIRE c.course_id IS UNIQUE",
    "CREATE CONSTRAINT topic_id_unique IF NOT EXISTS FOR (t:Topic) REQUIRE t.topic_id IS UNIQUE",
    "CREATE CONSTRAINT resource_id_unique IF NOT EXISTS FOR (r:Resource) REQUIRE r.resource_id IS UNIQUE",
    "CREATE CONSTRAINT comp_id_unique IF NOT EXISTS FOR (c:Competency) REQUIRE c.competency_id IS UNIQUE",
    "CREATE CONSTRAINT student_id_unique IF NOT EXISTS FOR (s:StudentProfile) REQUIRE s.student_id IS UNIQUE",
]


async def main() -> None:
    """Create Neo4j constraints."""
    print("=== Initialising Neo4j constraints ===")
    await init_neo4j()

    for cypher in CONSTRAINTS:
        label = cypher.split("FOR (")[1].split(")")[0] if "FOR (" in cypher else cypher[:60]
        await execute_write(cypher)
        print(f"  Created: {label}")

    await close_neo4j()
    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
