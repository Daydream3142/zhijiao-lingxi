"""Redis async client with get/set/delete helpers (all keys require TTL)."""

from __future__ import annotations

from typing import Any

from redis.asyncio import Redis

from src.config.settings import get_settings

# ── Client Singleton ─────────────────────────────────────────────

_redis: Redis | None = None  # type: ignore[type-arg]


def get_redis() -> Redis:  # type: ignore[type-arg]
    """Return the Redis async client (call after init_redis)."""
    if _redis is None:
        raise RuntimeError("Redis not initialised. Call init_redis() first.")
    return _redis


async def init_redis() -> None:
    """Create the Redis async client and verify connectivity."""
    global _redis  # noqa: PLW0603
    settings = get_settings()
    _redis = Redis.from_url(settings.redis_url, decode_responses=True)
    await _redis.ping()


async def close_redis() -> None:
    """Close the Redis client."""
    global _redis  # noqa: PLW0603
    if _redis is not None:
        await _redis.aclose()
        _redis = None


# ── Helpers (all operations enforce TTL) ─────────────────────────

# Default TTLs in seconds
DEFAULT_TTL = 3600  # 1 hour


async def redis_set(key: str, value: str, *, ttl: int = DEFAULT_TTL) -> None:
    """Set a string key with mandatory TTL."""
    await get_redis().set(key, value, ex=ttl)


async def redis_get(key: str) -> str | None:
    """Get a string value by key."""
    return await get_redis().get(key)  # type: ignore[return-value]


async def redis_delete(key: str) -> int:
    """Delete a key. Returns number of keys deleted."""
    return await get_redis().delete(key)


async def redis_set_json(key: str, data: dict[str, Any], *, ttl: int = DEFAULT_TTL) -> None:
    """Serialize *data* as JSON string and store with TTL."""
    import json

    await redis_set(key, json.dumps(data, ensure_ascii=False, default=str), ttl=ttl)


async def redis_get_json(key: str) -> dict[str, Any] | None:
    """Retrieve a JSON string and deserialize to dict."""
    import json

    raw = await redis_get(key)
    if raw is None:
        return None
    return json.loads(raw)  # type: ignore[no-any-return]
