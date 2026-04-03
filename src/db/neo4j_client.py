"""Neo4j async driver and query helpers."""

from __future__ import annotations

from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase

from src.config.settings import get_settings

# ── Driver Singleton ─────────────────────────────────────────────

_driver: AsyncDriver | None = None


def get_neo4j_driver() -> AsyncDriver:
    """Return the Neo4j async driver (call after init_neo4j)."""
    if _driver is None:
        raise RuntimeError("Neo4j not initialised. Call init_neo4j() first.")
    return _driver


async def init_neo4j() -> None:
    """Create the Neo4j async driver."""
    global _driver  # noqa: PLW0603
    settings = get_settings()
    _driver = AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    # Verify connectivity
    await _driver.verify_connectivity()


async def close_neo4j() -> None:
    """Close the Neo4j driver."""
    global _driver  # noqa: PLW0603
    if _driver is not None:
        await _driver.close()
        _driver = None


# ── Query Helpers ────────────────────────────────────────────────


async def execute_query(
    cypher: str,
    parameters: dict[str, Any] | None = None,
    *,
    database: str = "neo4j",
) -> list[dict[str, Any]]:
    """Run a read/write Cypher query and return records as dicts."""
    driver = get_neo4j_driver()
    async with driver.session(database=database) as session:
        result = await session.run(cypher, parameters or {})
        records = await result.data()
        return records


async def execute_write(
    cypher: str,
    parameters: dict[str, Any] | None = None,
    *,
    database: str = "neo4j",
) -> list[dict[str, Any]]:
    """Run a write transaction."""
    driver = get_neo4j_driver()

    async def _work(tx: Any) -> list[dict[str, Any]]:
        result = await tx.run(cypher, parameters or {})
        return await result.data()

    async with driver.session(database=database) as session:
        return await session.execute_write(_work)
