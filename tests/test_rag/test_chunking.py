"""Unit tests for RAG chunking module."""

from __future__ import annotations

from src.rag.chunking import chunk_document, chunk_text


def test_chunk_text_basic() -> None:
    """Should split long text into multiple chunks."""
    # Use varied sentences so the tokenizer doesn't compress repeated patterns
    sentences = [
        f"第{i}章讨论了工程伦理中关于安全责任的第{i}个核心概念。"
        f"这包括了设计者对公众安全负有的义务与规范第{i}条。"
        for i in range(1, 101)
    ]
    text = "\n".join(sentences)
    chunks = chunk_text(text, chunk_size=128, chunk_overlap=16)
    assert len(chunks) > 1
    assert all(len(c) > 0 for c in chunks)


def test_chunk_text_short_text() -> None:
    """Short text should produce a single chunk."""
    text = "这是一段很短的文字。"
    chunks = chunk_text(text, chunk_size=512, chunk_overlap=64)
    assert len(chunks) == 1
    assert chunks[0] == text


def test_chunk_text_empty() -> None:
    """Empty or whitespace-only text should return empty list."""
    assert chunk_text("") == []
    assert chunk_text("   ") == []


def test_chunk_document_attaches_metadata() -> None:
    """Each chunk should carry the provided metadata plus chunk_index."""
    sentences = [
        f"第{i}章讨论了工程伦理中关于安全责任的第{i}个核心概念。"
        for i in range(1, 101)
    ]
    text = "\n".join(sentences)
    meta = {"resource_id": "RES001", "chapter": "CH01"}
    chunks = chunk_document(text, meta, chunk_size=128, chunk_overlap=16)
    assert len(chunks) > 1
    for i, c in enumerate(chunks):
        assert c["chunk_index"] == i
        assert c["metadata"]["resource_id"] == "RES001"
        assert c["metadata"]["chapter"] == "CH01"
        assert "text" in c


def test_chunk_document_empty_content() -> None:
    """Empty content should return empty list."""
    result = chunk_document("", {"resource_id": "RES001"})
    assert result == []
