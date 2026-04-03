"""Unit tests for RAG retriever module (all external deps mocked)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.rag.retriever import (
    RetrievalConfig,
    _legacy_weighted_merge as _merge_results,
    graph_recommend,
    retrieve,
    semantic_search,
)


# ── semantic_search ──────────────────────────────────────────


def test_semantic_search_returns_results() -> None:
    """Should query ChromaDB and return formatted results."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {
        "ids": [["RES001_chunk_0", "RES002_chunk_0"]],
        "documents": [["内容一", "内容二"]],
        "distances": [[0.1, 0.3]],
        "metadatas": [[
            {"resource_id": "RES001", "chapter": "CH01"},
            {"resource_id": "RES002", "chapter": "CH02"},
        ]],
    }

    with (
        patch("src.rag.retriever.get_collection", return_value=mock_collection),
        patch("src.rag.retriever.generate_embeddings", return_value=[[0.1] * 10]),
    ):
        results = semantic_search("工程伦理", top_k=5)

    assert len(results) == 2
    assert results[0]["resource_id"] == "RES001"
    assert results[0]["score"] == pytest.approx(0.9, abs=0.01)
    assert results[0]["source"] == "semantic"


def test_semantic_search_with_filters() -> None:
    """Should pass filters to ChromaDB where clause."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {"ids": [[]], "documents": [[]], "distances": [[]], "metadatas": [[]]}

    with (
        patch("src.rag.retriever.get_collection", return_value=mock_collection),
        patch("src.rag.retriever.generate_embeddings", return_value=[[0.1] * 10]),
    ):
        semantic_search("query", filters={"course_id": "CRS001"})

    call_kwargs = mock_collection.query.call_args[1]
    assert call_kwargs["where"] == {"course_id": "CRS001"}


def test_semantic_search_empty_results() -> None:
    """Should return empty list when no results."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {"ids": [[]], "documents": [[]], "distances": [[]], "metadatas": [[]]}

    with (
        patch("src.rag.retriever.get_collection", return_value=mock_collection),
        patch("src.rag.retriever.generate_embeddings", return_value=[[0.1] * 10]),
    ):
        results = semantic_search("nothing")

    assert results == []


# ── graph_recommend ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_graph_recommend_returns_results() -> None:
    """Should query Neo4j and return normalised results."""
    neo4j_records = [
        {
            "resource_id": "RES001",
            "resource_type": "video",
            "format": "mp4",
            "source": "library",
            "rating": 4.5,
            "relevance_score": 90,
            "usage_scenario": "lecture",
            "topic_ids": ["TP001"],
        },
    ]

    with patch("src.rag.retriever.execute_query", new_callable=AsyncMock, return_value=neo4j_records):
        results = await graph_recommend(["TP001"], limit=10)

    assert len(results) == 1
    assert results[0]["resource_id"] == "RES001"
    assert results[0]["score"] == pytest.approx(0.9, abs=0.01)
    assert results[0]["source"] == "graph"


@pytest.mark.asyncio
async def test_graph_recommend_empty_topics() -> None:
    """Empty topic list should return empty results without calling Neo4j."""
    results = await graph_recommend([])
    assert results == []


# ── _merge_results ───────────────────────────────────────────


def test_merge_results_deduplicates() -> None:
    """Same resource from both sources should be merged with combined score."""
    sem = [{"resource_id": "R1", "score": 0.8, "text": "t1", "metadata": {}}]
    graph = [{"resource_id": "R1", "score": 0.9, "metadata": {}}]

    merged = _merge_results(sem, graph)
    assert len(merged) == 1
    # 0.8 * 0.6 + 0.9 * 0.4 = 0.48 + 0.36 = 0.84
    assert merged[0]["score"] == pytest.approx(0.84, abs=0.01)
    assert "semantic" in merged[0]["sources"]
    assert "graph" in merged[0]["sources"]


def test_merge_results_preserves_unique() -> None:
    """Resources appearing in only one source should still be included."""
    sem = [{"resource_id": "R1", "score": 0.7, "text": "t1", "metadata": {}}]
    graph = [{"resource_id": "R2", "score": 0.6, "metadata": {}}]

    merged = _merge_results(sem, graph)
    assert len(merged) == 2
    ids = {m["resource_id"] for m in merged}
    assert ids == {"R1", "R2"}


def test_merge_results_sorted_by_score() -> None:
    """Results should be sorted by score descending."""
    sem = [
        {"resource_id": "R1", "score": 0.3, "text": "", "metadata": {}},
        {"resource_id": "R2", "score": 0.9, "text": "", "metadata": {}},
    ]
    merged = _merge_results(sem, [])
    assert merged[0]["resource_id"] == "R2"


# ── retrieve (full pipeline) ────────────────────────────────


@pytest.mark.asyncio
async def test_retrieve_combines_sources() -> None:
    """Full pipeline should merge semantic and graph results."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {
        "ids": [["R1_chunk_0"]],
        "documents": [["内容"]],
        "distances": [[0.2]],
        "metadatas": [[{"resource_id": "R1"}]],
    }
    neo4j_records = [
        {
            "resource_id": "R2",
            "resource_type": "text",
            "format": "pdf",
            "source": "",
            "rating": 0.0,
            "relevance_score": 80,
            "usage_scenario": "",
            "topic_ids": ["TP001"],
        },
    ]

    with (
        patch("src.rag.retriever.get_collection", return_value=mock_collection),
        patch("src.rag.retriever.generate_embeddings", return_value=[[0.1] * 10]),
        patch("src.rag.retriever.execute_query", new_callable=AsyncMock, return_value=neo4j_records),
    ):
        results = await retrieve(
            "工程伦理",
            knowledge_point_ids=["TP001"],
            top_k=5,
        )

    assert len(results) == 2
    resource_ids = {r["resource_id"] for r in results}
    assert "R1" in resource_ids
    assert "R2" in resource_ids


@pytest.mark.asyncio
async def test_retrieve_semantic_only() -> None:
    """Without knowledge_point_ids, only semantic results should be returned."""
    mock_collection = MagicMock()
    mock_collection.query.return_value = {
        "ids": [["R1_chunk_0"]],
        "documents": [["内容"]],
        "distances": [[0.15]],
        "metadatas": [[{"resource_id": "R1"}]],
    }

    # Use config that disables BM25/graph to test semantic-only path
    semantic_only_config = RetrievalConfig(
        enable_bm25=False, enable_graph=False, enable_rrf=False,
    )
    with (
        patch("src.rag.retriever.get_collection", return_value=mock_collection),
        patch("src.rag.retriever.generate_embeddings", return_value=[[0.1] * 10]),
    ):
        results = await retrieve("搜索内容", top_k=5, config=semantic_only_config)

    assert len(results) == 1
    assert results[0]["resource_id"] == "R1"
