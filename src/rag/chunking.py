"""Text chunking strategies for RAG indexing pipeline."""

from __future__ import annotations

import re

from src.utils.logger import get_logger

logger = get_logger(__name__)

# Default chunking parameters — bge-m3 supports 8192 tokens.
# 800 Chinese chars ≈ 500-600 tokens, safe margin for complete paragraphs.
DEFAULT_CHUNK_SIZE = 800
DEFAULT_CHUNK_OVERLAP = 100

# Sentence-ending regex for Chinese / mixed text
_SENTENCE_RE = re.compile(r"(?<=[。！？；\n])")


def split_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split *text* into overlapping chunks respecting paragraph / sentence boundaries.

    Strategy:
      1. Split on paragraph boundaries (``\\n\\n``).
      2. If a paragraph exceeds *chunk_size*, split on sentence boundaries.
      3. If a sentence still exceeds *chunk_size*, hard-cut at *chunk_size*.
      4. Merge small pieces until they approach *chunk_size*, then start a new chunk.
      5. Consecutive chunks share an *overlap* character suffix/prefix.

    Args:
        text: Raw text to split.
        chunk_size: Target max characters per chunk.
        overlap: Overlap characters between adjacent chunks.

    Returns:
        List of text chunks (may be empty if *text* is blank).
    """
    text = text.strip()
    if not text:
        return []

    # Step 1 & 2: break into atomic pieces (sentence-level or smaller)
    pieces: list[str] = []
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= chunk_size:
            pieces.append(paragraph)
        else:
            # Split paragraph into sentences
            sentences = _SENTENCE_RE.split(paragraph)
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(sent) <= chunk_size:
                    pieces.append(sent)
                else:
                    # Hard-cut oversized sentence
                    for j in range(0, len(sent), chunk_size):
                        pieces.append(sent[j:j + chunk_size])

    # Step 3: merge pieces into chunks up to chunk_size
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = (current + "\n" + piece) if current else piece
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = piece
    if current:
        chunks.append(current)

    # Step 4: add overlap between consecutive chunks
    if overlap > 0 and len(chunks) > 1:
        overlapped: list[str] = [chunks[0]]
        for i in range(1, len(chunks)):
            prefix = chunks[i - 1][-overlap:]
            overlapped.append(prefix + chunks[i])
        chunks = overlapped

    return chunks


def chunk_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split *text* into overlapping chunks using sentence-aware splitting.

    Args:
        text: Raw text content to split.
        chunk_size: Target number of characters per chunk.
        chunk_overlap: Number of overlapping characters between adjacent chunks.

    Returns:
        A list of text chunks.  Empty list if *text* is blank.
    """
    chunks = split_text(text, chunk_size=chunk_size, overlap=chunk_overlap)
    logger.debug("Split text (len=%d) into %d chunks (size=%d, overlap=%d)",
                 len(text), len(chunks), chunk_size, chunk_overlap)
    return chunks


async def add_contextual_prefix(
    chunks: list[str],
    *,
    doc_title: str = "",
    full_text: str = "",
) -> list[str]:
    """Add a 1-sentence contextual prefix to each chunk for better retrieval.

    Uses the LLM to generate a brief context sentence describing where
    each chunk sits within the overall document. Called at indexing time.

    Args:
        chunks: List of text chunks.
        doc_title: Title of the source document.
        full_text: Full document text (truncated internally for context).

    Returns:
        Chunks with ``[上下文: ...]`` prefix prepended.
    """
    if not chunks:
        return chunks

    from src.agents.llm import invoke_with_fallback
    from langchain_core.messages import HumanMessage, SystemMessage

    # Use first 500 chars of full text as document overview
    doc_overview = full_text[:500] if full_text else ""
    title_hint = f"文档标题: {doc_title}\n" if doc_title else ""

    prefixed: list[str] = []
    # Process in batches of 5 to reduce LLM calls
    batch_size = 5
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]
        chunk_list = "\n---\n".join(
            f"[块{j}] {c[:150]}" for j, c in enumerate(batch)
        )

        messages = [
            SystemMessage(content=(
                "你是一个文档索引专家。为每个文本块生成一句简短的上下文描述（10-20字），"
                "说明该块在文档中的位置或主题。每行一个，格式为纯文本，不加编号。"
            )),
            HumanMessage(content=(
                f"{title_hint}文档概要: {doc_overview}\n\n"
                f"以下是{len(batch)}个文本块，请为每个生成一句上下文描述:\n{chunk_list}"
            )),
        ]

        try:
            response = await invoke_with_fallback(messages, task_type="reflection")
            lines = [l.strip() for l in response.content.strip().split("\n") if l.strip()]

            for j, chunk in enumerate(batch):
                if j < len(lines):
                    prefix = lines[j].strip("[]（）()·- 、")
                    prefixed.append(f"[上下文: {prefix}] {chunk}")
                else:
                    prefixed.append(chunk)
        except Exception as e:
            logger.warning("Contextual prefix generation failed for batch %d: %s", i // batch_size, e)
            prefixed.extend(batch)

    return prefixed


def chunk_document(
    text: str,
    metadata: dict,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[dict]:
    """Chunk a document and attach metadata to each chunk.

    Args:
        text: Raw document text.
        metadata: Metadata dict to attach to every chunk (e.g. resource_id, chapter).

    Returns:
        A list of dicts, each with keys ``text``, ``metadata``, ``chunk_index``.
    """
    chunks = chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return [
        {
            "text": chunk,
            "metadata": {**metadata, "chunk_index": i},
            "chunk_index": i,
        }
        for i, chunk in enumerate(chunks)
    ]
