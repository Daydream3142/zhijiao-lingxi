"""MongoDB async client and base repository using Motor."""

from __future__ import annotations

from typing import Any

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from src.config.settings import get_settings

# ── Client Singleton ─────────────────────────────────────────────

_client: AsyncIOMotorClient | None = None  # type: ignore[type-arg]
_db: AsyncIOMotorDatabase | None = None  # type: ignore[type-arg]


def get_mongo_db() -> AsyncIOMotorDatabase:  # type: ignore[type-arg]
    """Return the Motor database instance (call after init_mongodb)."""
    if _db is None:
        raise RuntimeError("MongoDB not initialised. Call init_mongodb() first.")
    return _db


async def init_mongodb() -> None:
    """Initialise Motor client and select the database."""
    global _client, _db  # noqa: PLW0603
    settings = get_settings()
    _client = AsyncIOMotorClient(settings.mongodb_url)
    _db = _client[settings.mongodb_database]


async def close_mongodb() -> None:
    """Close the Motor client."""
    global _client, _db  # noqa: PLW0603
    if _client is not None:
        _client.close()
        _client = None
        _db = None


# ── Base Repository ──────────────────────────────────────────────


class MongoRepository:
    """Thin async CRUD wrapper around a Motor collection."""

    def __init__(self, collection_name: str) -> None:
        self._collection_name = collection_name

    @property
    def _col(self):  # type: ignore[no-untyped-def]
        """Return the underlying Motor collection."""
        return get_mongo_db()[self._collection_name]

    async def insert_one(self, document: dict[str, Any]) -> str:
        """Insert a document and return its inserted_id as string."""
        result = await self._col.insert_one(document)
        return str(result.inserted_id)

    async def find_one(
        self, filter_: dict[str, Any], projection: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Find a single document matching *filter_*."""
        return await self._col.find_one(filter_, projection)  # type: ignore[return-value]

    async def find_many(
        self,
        filter_: dict[str, Any],
        projection: dict[str, Any] | None = None,
        *,
        limit: int = 100,
        sort: list[tuple[str, int]] | None = None,
    ) -> list[dict[str, Any]]:
        """Return a list of documents matching *filter_*."""
        cursor = self._col.find(filter_, projection)
        if sort:
            cursor = cursor.sort(sort)
        cursor = cursor.limit(limit)
        return await cursor.to_list(length=limit)

    async def update_one(
        self, filter_: dict[str, Any], update: dict[str, Any], *, upsert: bool = False
    ) -> int:
        """Update one document. Returns modified count."""
        result = await self._col.update_one(filter_, update, upsert=upsert)
        return result.modified_count

    async def delete_one(self, filter_: dict[str, Any]) -> int:
        """Delete one document. Returns deleted count."""
        result = await self._col.delete_one(filter_)
        return result.deleted_count
