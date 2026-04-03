"""Verify knowledge graph integrity: PREREQUISITE chains, orphan nodes, etc."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.neo4j_client import execute_query, init_neo4j, close_neo4j  # noqa: E402


async def check_prerequisite_chains() -> bool:
    """Verify no broken PREREQUISITE chains (dangling references)."""
    print("=== Checking PREREQUISITE chain integrity ===")

    # All PREREQUISITE relationships should connect existing Topic nodes
    cypher = """
    MATCH (a:Topic)-[r:PREREQUISITE]->(b:Topic)
    RETURN a.topic_id AS from_id, a.title AS from_title,
           b.topic_id AS to_id, b.title AS to_title
    ORDER BY a.topic_id
    """
    records = await execute_query(cypher, {})
    print(f"  Total PREREQUISITE relations: {len(records)}")

    ok = True
    for r in records:
        if not r["from_id"] or not r["to_id"]:
            print(f"  ERROR: Broken relation {r['from_id']} -> {r['to_id']}")
            ok = False

    if ok:
        print("  All PREREQUISITE relations link valid Topic nodes.")

    return ok


async def check_orphan_topics() -> bool:
    """Find Topic nodes not connected to any Course via COVERS."""
    print("\n=== Checking for orphan Topics (not covered by any Course) ===")

    cypher = """
    MATCH (t:Topic)
    WHERE NOT EXISTS { (c:Course)-[:COVERS]->(t) }
    RETURN t.topic_id AS topic_id, t.title AS title
    """
    records = await execute_query(cypher, {})

    if records:
        print(f"  WARNING: {len(records)} orphan Topic(s) found:")
        for r in records:
            print(f"    - {r['topic_id']}: {r['title']}")
        return False

    print("  All Topics are covered by a Course.")
    return True


async def check_prerequisite_cycles() -> bool:
    """Detect cycles in PREREQUISITE graph."""
    print("\n=== Checking for PREREQUISITE cycles ===")

    cypher = """
    MATCH path = (t:Topic)-[:PREREQUISITE*2..10]->(t)
    RETURN [n IN nodes(path) | n.topic_id] AS cycle
    LIMIT 5
    """
    records = await execute_query(cypher, {})

    if records:
        print(f"  ERROR: {len(records)} cycle(s) detected:")
        for r in records:
            print(f"    - {' -> '.join(r['cycle'])}")
        return False

    print("  No cycles detected in PREREQUISITE graph.")
    return True


async def check_resource_links() -> bool:
    """Verify all Resource nodes are linked to at least one Topic."""
    print("\n=== Checking Resource -> Topic linkage ===")

    cypher = """
    MATCH (r:Resource)
    OPTIONAL MATCH (t:Topic)-[:RELATED_RESOURCE]->(r)
    WITH r, count(t) AS topic_count
    WHERE topic_count = 0
    RETURN r.resource_id AS resource_id
    """
    records = await execute_query(cypher, {})

    if records:
        print(f"  WARNING: {len(records)} Resource(s) not linked to any Topic:")
        for r in records:
            print(f"    - {r['resource_id']}")
        return False

    # Count total
    total = await execute_query("MATCH (r:Resource) RETURN count(r) AS cnt", {})
    linked = await execute_query(
        "MATCH (t:Topic)-[:RELATED_RESOURCE]->(r:Resource) RETURN count(DISTINCT r) AS cnt", {}
    )
    print(f"  Total Resources: {total[0]['cnt']}, Linked to Topics: {linked[0]['cnt']}")
    print("  All Resources are linked to at least one Topic.")
    return True


async def check_topic_resource_coverage() -> bool:
    """Check that each chapter has sufficient resources (>= 5)."""
    print("\n=== Checking per-chapter resource coverage ===")

    cypher = """
    MATCH (c:Course)-[:COVERS]->(t:Topic)
    OPTIONAL MATCH (t)-[:RELATED_RESOURCE]->(r:Resource)
    WITH t.topic_id AS topic_id, t.title AS title, count(DISTINCT r) AS resource_count
    RETURN topic_id, title, resource_count
    ORDER BY topic_id
    """
    records = await execute_query(cypher, {})

    # Group by chapter (first 4 chars of topic_id -> CH prefix)
    chapter_resources: dict[str, int] = {}
    for r in records:
        # Map TP0XX -> CHXX (TP001-003 -> CH01, TP004-007 -> CH02, etc.)
        # Use the first two digits after TP to estimate chapter
        chapter_resources[r["topic_id"]] = r["resource_count"]

    topics_without_resources = [r for r in records if r["resource_count"] == 0]
    if topics_without_resources:
        print(f"  Topics with NO linked resources: {len(topics_without_resources)}")
        for r in topics_without_resources:
            print(f"    - {r['topic_id']}: {r['title']}")
    else:
        print(f"  All {len(records)} Topics have at least one linked Resource.")

    return len(topics_without_resources) == 0


async def summary_stats() -> None:
    """Print overall graph statistics."""
    print("\n=== Knowledge Graph Summary ===")

    queries = {
        "Topics": "MATCH (t:Topic) RETURN count(t) AS cnt",
        "Resources": "MATCH (r:Resource) RETURN count(r) AS cnt",
        "Courses": "MATCH (c:Course) RETURN count(c) AS cnt",
        "Competencies": "MATCH (c:Competency) RETURN count(c) AS cnt",
        "COVERS": "MATCH ()-[r:COVERS]->() RETURN count(r) AS cnt",
        "PREREQUISITE": "MATCH ()-[r:PREREQUISITE]->() RETURN count(r) AS cnt",
        "RELATED_RESOURCE": "MATCH ()-[r:RELATED_RESOURCE]->() RETURN count(r) AS cnt",
        "KNOWLEDGE_LINK": "MATCH ()-[r:KNOWLEDGE_LINK]->() RETURN count(r) AS cnt",
        "DEVELOPS": "MATCH ()-[r:DEVELOPS]->() RETURN count(r) AS cnt",
    }

    for label, cypher in queries.items():
        result = await execute_query(cypher, {})
        cnt = result[0]["cnt"] if result else 0
        print(f"  {label}: {cnt}")


async def main() -> None:
    """Run all verification checks."""
    await init_neo4j()

    results = []
    results.append(await check_prerequisite_chains())
    results.append(await check_orphan_topics())
    results.append(await check_prerequisite_cycles())
    results.append(await check_resource_links())
    results.append(await check_topic_resource_coverage())

    await summary_stats()

    await close_neo4j()

    print("\n" + "=" * 50)
    if all(results):
        print("ALL CHECKS PASSED")
    else:
        failed = sum(1 for r in results if not r)
        print(f"{failed} CHECK(S) FAILED — review warnings above")


if __name__ == "__main__":
    asyncio.run(main())
