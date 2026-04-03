"""Unit tests for memory_service (MongoDB + ChromaDB + Redis layers)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.services import memory_service


# ── load_teacher_profile ──────────────────────────────────────


@pytest.mark.asyncio
async def test_load_teacher_profile_returns_cached() -> None:
    """Should return Redis-cached profile without hitting MongoDB."""
    cached = {"teacher_id": "TCH001", "teaching_style": "讨论式"}
    with (
        patch.object(memory_service, "redis_get_json", new_callable=AsyncMock, return_value=cached),
        patch.object(memory_service._teacher_profile_repo, "find_one", new_callable=AsyncMock) as mock_mongo,
    ):
        result = await memory_service.load_teacher_profile("TCH001")

    assert result == cached
    mock_mongo.assert_not_called()


@pytest.mark.asyncio
async def test_load_teacher_profile_falls_back_to_mongo() -> None:
    """When Redis misses, should load from MongoDB and cache the result."""
    mongo_doc = {"_id": "obj123", "teacher_id": "TCH001", "preferences": {"style": "讨论式"}}
    with (
        patch.object(memory_service, "redis_get_json", new_callable=AsyncMock, return_value=None),
        patch.object(
            memory_service._teacher_profile_repo, "find_one",
            new_callable=AsyncMock, return_value=mongo_doc,
        ),
        patch.object(memory_service, "redis_set_json", new_callable=AsyncMock) as mock_cache,
    ):
        result = await memory_service.load_teacher_profile("TCH001")

    assert result is not None
    assert result["teacher_id"] == "TCH001"
    assert "_id" not in result  # _id stripped
    mock_cache.assert_called_once()


@pytest.mark.asyncio
async def test_load_teacher_profile_returns_none_when_missing() -> None:
    """Should return None if not in cache nor MongoDB."""
    with (
        patch.object(memory_service, "redis_get_json", new_callable=AsyncMock, return_value=None),
        patch.object(
            memory_service._teacher_profile_repo, "find_one",
            new_callable=AsyncMock, return_value=None,
        ),
    ):
        result = await memory_service.load_teacher_profile("TCH_UNKNOWN")

    assert result is None


# ── update_teacher_profile ────────────────────────────────────


@pytest.mark.asyncio
async def test_update_teacher_profile_upserts_and_invalidates_cache() -> None:
    """Should update MongoDB and delete Redis cache."""
    with (
        patch.object(
            memory_service._teacher_profile_repo, "update_one",
            new_callable=AsyncMock, return_value=1,
        ) as mock_update,
        patch.object(memory_service, "redis_delete", new_callable=AsyncMock) as mock_del,
    ):
        await memory_service.update_teacher_profile("TCH001", {"preferences": {"theme": "dark"}})

    mock_update.assert_called_once()
    call_args = mock_update.call_args
    assert call_args[0][0] == {"teacher_id": "TCH001"}
    assert "preferences" in call_args[0][1]["$set"]
    mock_del.assert_called_once_with("cache:profile:TCH001")


# ── load_memory_context ───────────────────────────────────────


@pytest.mark.asyncio
async def test_load_memory_context_returns_joined_summaries() -> None:
    """Should query ChromaDB and join top-k results."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {
        "documents": [["摘要1：工程伦理讨论", "摘要2：案例分析回顾"]],
    }
    with patch.object(memory_service, "get_collection", return_value=mock_collection):
        result = await memory_service.load_memory_context("TCH001", "工程伦理")

    assert "摘要1" in result
    assert "摘要2" in result
    assert "\n---\n" in result
    mock_collection.query.assert_called_once()


@pytest.mark.asyncio
async def test_load_memory_context_returns_empty_when_no_results() -> None:
    """Should return empty string when ChromaDB has no matches."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {"documents": [[]]}
    with patch.object(memory_service, "get_collection", return_value=mock_collection):
        result = await memory_service.load_memory_context("TCH001", "未知主题")

    assert result == ""


# ── save_dialogue_summary ─────────────────────────────────────


@pytest.mark.asyncio
async def test_save_dialogue_summary_writes_to_mongo_and_chroma() -> None:
    """Should persist summary in both MongoDB and ChromaDB."""
    mock_collection = MagicMock()
    with (
        patch.object(
            memory_service._dialogue_history_repo, "update_one",
            new_callable=AsyncMock, return_value=1,
        ) as mock_mongo,
        patch.object(memory_service, "get_collection", return_value=mock_collection),
    ):
        await memory_service.save_dialogue_summary(
            teacher_id="TCH001",
            session_id="sess-abc",
            summary="本次讨论了工程伦理的核心原则",
            topic="工程伦理",
        )

    mock_mongo.assert_called_once()
    mock_collection.upsert.assert_called_once()
    upsert_kwargs = mock_collection.upsert.call_args
    assert upsert_kwargs[1]["ids"] == ["TCH001:sess-abc"]
    assert "工程伦理" in upsert_kwargs[1]["documents"][0]


# ── Short-term dialogue messages ──────────────────────────────


@pytest.mark.asyncio
async def test_save_and_load_dialogue_messages() -> None:
    """Should round-trip messages through Redis."""
    messages = [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "你好，有什么可以帮您？"},
    ]
    stored: dict = {}

    async def fake_set(key: str, data: dict, *, ttl: int = 3600) -> None:
        stored[key] = data

    async def fake_get(key: str) -> dict | None:
        return stored.get(key)

    with (
        patch.object(memory_service, "redis_set_json", side_effect=fake_set),
        patch.object(memory_service, "redis_get_json", side_effect=fake_get),
    ):
        await memory_service.save_dialogue_messages("TCH001", "sess-1", messages)
        loaded = await memory_service.load_dialogue_messages("TCH001", "sess-1")

    assert loaded == messages


@pytest.mark.asyncio
async def test_load_dialogue_messages_returns_empty_on_miss() -> None:
    """Should return empty list when Redis key is missing."""
    with patch.object(memory_service, "redis_get_json", new_callable=AsyncMock, return_value=None):
        result = await memory_service.load_dialogue_messages("TCH001", "sess-missing")

    assert result == []
