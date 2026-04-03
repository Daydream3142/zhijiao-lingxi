"""Unit tests for RAG indexer module (all external deps mocked)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.rag.indexer import batch_index_resources, generate_embeddings, index_resource


# ── generate_embeddings ──────────────────────────────────────


def test_generate_embeddings_returns_vectors() -> None:
    """Should return a list of float lists."""
    mock_fn = MagicMock(return_value=[[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]])

    with patch("src.rag.indexer._embed_fn", mock_fn):
        result = generate_embeddings(["text1", "text2"])

    assert len(result) == 2
    assert len(result[0]) == 3
    mock_fn.assert_called_once_with(["text1", "text2"])


def test_generate_embeddings_empty_input() -> None:
    """Empty list should return empty list without calling embed fn."""
    result = generate_embeddings([])
    assert result == []


# ── index_resource ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_index_resource_stores_chunks() -> None:
    """Should chunk text, embed, and upsert into ChromaDB + Neo4j."""
    mock_collection = MagicMock()
    mock_embed = MagicMock(return_value=[[0.1] * 10, [0.2] * 10])

    with (
        patch("src.rag.indexer._embed_fn", mock_embed),
        patch("src.rag.indexer.get_collection", return_value=mock_collection),
        patch("src.rag.indexer.execute_write", new_callable=AsyncMock) as mock_neo4j,
    ):
        count = await index_resource(
            resource_id="RES001",
            content="这是一段测试内容。" * 60,
            metadata={
                "resource_type": "text",
                "course_id": "CRS001",
                "chapter": "CH01",
                "knowledge_points": ["TP001"],
            },
        )

    assert count > 0
    mock_collection.upsert.assert_called_once()
    # Should have called Neo4j twice: once for MERGE Resource, once for RELATED_RESOURCE link
    assert mock_neo4j.call_count == 2


@pytest.mark.asyncio
async def test_index_resource_empty_content() -> None:
    """Empty content should return 0 chunks and not call ChromaDB."""
    mock_collection = MagicMock()

    with (
        patch("src.rag.indexer.get_collection", return_value=mock_collection),
    ):
        count = await index_resource(
            resource_id="RES002",
            content="",
            metadata={},
        )

    assert count == 0
    mock_collection.upsert.assert_not_called()


@pytest.mark.asyncio
async def test_index_resource_no_knowledge_points() -> None:
    """Without knowledge_points, Neo4j link query should not be called."""
    mock_collection = MagicMock()
    mock_embed = MagicMock(return_value=[[0.1] * 10])

    with (
        patch("src.rag.indexer._embed_fn", mock_embed),
        patch("src.rag.indexer.get_collection", return_value=mock_collection),
        patch("src.rag.indexer.execute_write", new_callable=AsyncMock) as mock_neo4j,
    ):
        await index_resource(
            resource_id="RES003",
            content="短文本内容测试。",
            metadata={"resource_type": "text"},
        )

    # Only the MERGE Resource call, no link call
    assert mock_neo4j.call_count == 1


# ── batch_index_resources ────────────────────────────────────


@pytest.mark.asyncio
async def test_batch_index_resources() -> None:
    """Should index multiple resources and return counts."""
    mock_collection = MagicMock()
    mock_embed = MagicMock(return_value=[[0.1] * 10])

    with (
        patch("src.rag.indexer._embed_fn", mock_embed),
        patch("src.rag.indexer.get_collection", return_value=mock_collection),
        patch("src.rag.indexer.execute_write", new_callable=AsyncMock),
    ):
        results = await batch_index_resources([
            {"resource_id": "R1", "content": "内容一", "metadata": {}},
            {"resource_id": "R2", "content": "内容二", "metadata": {}},
        ])

    assert results["R1"] > 0
    assert results["R2"] > 0


@pytest.mark.asyncio
async def test_batch_index_handles_errors() -> None:
    """Should not crash if one resource fails; returns 0 for that resource."""
    mock_collection = MagicMock()
    mock_collection.upsert.side_effect = [RuntimeError("DB error"), None]
    mock_embed = MagicMock(return_value=[[0.1] * 10])

    with (
        patch("src.rag.indexer._embed_fn", mock_embed),
        patch("src.rag.indexer.get_collection", return_value=mock_collection),
        patch("src.rag.indexer.execute_write", new_callable=AsyncMock),
    ):
        results = await batch_index_resources([
            {"resource_id": "R1", "content": "失败", "metadata": {}},
            {"resource_id": "R2", "content": "成功", "metadata": {}},
        ])

    assert results["R1"] == 0
    assert results["R2"] > 0
