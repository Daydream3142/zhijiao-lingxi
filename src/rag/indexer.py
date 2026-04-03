"""RAG Indexer: embed document chunks and write to ChromaDB + Neo4j."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from src.config.settings import get_settings
from src.db.chroma import TEACHING_RESOURCES, get_collection
from src.db.neo4j_client import execute_write
from src.rag.chunking import chunk_document
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Embedding helper ─────────────────────────────────────────

_embed_fn = None


def _init_embedding_fn() -> None:
    """Lazily initialise the embedding function based on settings."""
    global _embed_fn  # noqa: PLW0603
    settings = get_settings()

    if settings.embedding_provider == "local":
        try:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(settings.embedding_model)
            logger.info("Loaded local embedding model: %s", settings.embedding_model)

            def _local_embed(texts: list[str]) -> list[list[float]]:
                vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
                return vecs.tolist()

            _embed_fn = _local_embed
            return
        except ImportError:
            logger.warning(
                "sentence-transformers not installed; falling back to API embedding. "
                "Install with: pip install sentence-transformers"
            )

    # Fallback: use OpenAI-compatible API embedding via raw client
    # (bypass LangChain's _get_len_safe_embeddings which uses tiktoken —
    #  tiktoken underestimates BGE token count for Chinese text, causing 413)
    from openai import OpenAI
    api_key = settings.embedding_api_key or settings.llm_api_key
    base_url = settings.embedding_base_url or settings.llm_base_url
    model_name = settings.embedding_api_model
    raw_client = OpenAI(api_key=api_key, base_url=base_url)
    logger.info("Using API embedding: model=%s, base_url=%s", model_name, base_url)

    def _api_embed(texts: list[str]) -> list[list[float]]:
        resp = raw_client.embeddings.create(model=model_name, input=texts)
        return [d.embedding for d in resp.data]

    _embed_fn = _api_embed


EMBED_BATCH_SIZE = 32

# Safety limit: truncate texts before sending to embedding API.
# bge-m3 supports 8192 tokens; 1000 chars is a safety fallback only.
MAX_EMBED_CHARS = 1000


def generate_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embedding vectors for a list of texts.

    Args:
        texts: Texts to embed.

    Returns:
        List of embedding vectors (each a list of floats).
    """
    if not texts:
        return []
    global _embed_fn  # noqa: PLW0603
    if _embed_fn is None:
        _init_embedding_fn()

    # Truncate oversized texts as a safety net
    safe_texts = [t[:MAX_EMBED_CHARS] for t in texts]

    # Batch to respect API limits (e.g. SiliconFlow max 32 per request)
    all_vecs: list[list[float]] = []
    for i in range(0, len(safe_texts), EMBED_BATCH_SIZE):
        batch = safe_texts[i:i + EMBED_BATCH_SIZE]
        all_vecs.extend(_embed_fn(batch))  # type: ignore[misc]
    return all_vecs


CONCURRENT_EMBED_BATCHES = 3


async def generate_embeddings_async(texts: list[str]) -> list[list[float]]:
    """Generate embedding vectors asynchronously with concurrent batches.

    Args:
        texts: Texts to embed.

    Returns:
        List of embedding vectors (each a list of floats).
    """
    if not texts:
        return []
    global _embed_fn  # noqa: PLW0603
    if _embed_fn is None:
        _init_embedding_fn()

    safe_texts = [t[:MAX_EMBED_CHARS] for t in texts]
    batches = [safe_texts[i:i + EMBED_BATCH_SIZE] for i in range(0, len(safe_texts), EMBED_BATCH_SIZE)]

    semaphore = asyncio.Semaphore(CONCURRENT_EMBED_BATCHES)

    async def embed_batch(batch: list[str]) -> list[list[float]]:
        async with semaphore:
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, _embed_fn, batch)  # type: ignore[arg-type]

    results = await asyncio.gather(*[embed_batch(b) for b in batches])
    return [v for batch_result in results for v in batch_result]


# ── Index a single resource ──────────────────────────────────


async def index_resource(
    resource_id: str,
    content: str,
    metadata: dict[str, Any],
    *,
    enable_contextual_prefix: bool = False,
) -> int:
    """Chunk, embed, and store a single resource in ChromaDB + Neo4j.

    Args:
        resource_id: Unique resource identifier.
        content: Full text content of the resource.
        metadata: Resource metadata (resource_type, course_id, chapter, etc.).
        enable_contextual_prefix: If True, add LLM-generated context prefix to each chunk.

    Returns:
        Number of chunks indexed.
    """
    # Build per-chunk metadata
    base_meta = {
        "resource_id": resource_id,
        "resource_type": metadata.get("resource_type", "text"),
        "course_id": metadata.get("course_id", ""),
        "chapter": metadata.get("chapter", ""),
        "difficulty": metadata.get("difficulty", "medium"),
        "format": metadata.get("format", ""),
        "upload_time": metadata.get("upload_time", datetime.now(tz=timezone.utc).isoformat()),
        "title": metadata.get("title", ""),
    }

    chunks = chunk_document(content, base_meta)
    if not chunks:
        logger.warning("No chunks produced for resource %s (empty content?)", resource_id)
        return 0

    # Optional: add contextual prefix to chunks
    texts = [c["text"] for c in chunks]
    if enable_contextual_prefix:
        from src.rag.chunking import add_contextual_prefix
        texts = await add_contextual_prefix(
            texts,
            doc_title=metadata.get("title", ""),
            full_text=content,
        )
        # Update chunk texts with prefixed versions
        for i, text in enumerate(texts):
            chunks[i]["text"] = text
    embeddings = await generate_embeddings_async(texts)

    # Write to ChromaDB
    collection = get_collection(TEACHING_RESOURCES)
    ids = [f"{resource_id}_chunk_{i}" for i in range(len(chunks))]
    metadatas = [c["metadata"] for c in chunks]
    # Remove chunk_index from metadata stored in ChromaDB (not in schema)
    for m in metadatas:
        m.pop("chunk_index", None)

    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=texts,
        metadatas=metadatas,
    )
    logger.info("Indexed %d chunks for resource %s into ChromaDB", len(chunks), resource_id)

    # Incrementally update BM25 index
    from src.rag.retriever import get_bm25_retriever
    get_bm25_retriever().add_documents(ids, texts, metadatas)

    # Sync Neo4j: ensure Resource node exists
    await _sync_neo4j_resource(resource_id, metadata)

    return len(chunks)


async def _sync_neo4j_resource(resource_id: str, metadata: dict[str, Any]) -> None:
    """Create or update a Resource node in Neo4j."""
    cypher = """
    MERGE (r:Resource {resource_id: $resource_id})
    SET r.type = $type,
        r.format = $format,
        r.source = $source,
        r.rating = $rating,
        r.usage_count = $usage_count,
        r.title = $title
    """
    await execute_write(cypher, {
        "resource_id": resource_id,
        "type": metadata.get("resource_type", "text"),
        "format": metadata.get("format", ""),
        "source": metadata.get("source", ""),
        "rating": metadata.get("rating", 0.0),
        "usage_count": metadata.get("usage_count", 0),
        "title": metadata.get("title", ""),
    })

    # Link to knowledge points if provided
    knowledge_points = metadata.get("knowledge_points", [])
    if knowledge_points:
        link_cypher = """
        UNWIND $topics AS tid
        MATCH (t:Topic {topic_id: tid})
        MATCH (r:Resource {resource_id: $resource_id})
        MERGE (t)-[rel:RELATED_RESOURCE]->(r)
        ON CREATE SET rel.relevance_score = 80, rel.usage_scenario = 'auto_indexed'
        """
        await execute_write(link_cypher, {
            "resource_id": resource_id,
            "topics": knowledge_points,
        })


# ── Batch indexing ───────────────────────────────────────────


async def batch_index_resources(
    resources: list[dict[str, Any]],
) -> dict[str, int]:
    """Index multiple resources.

    Args:
        resources: List of dicts, each with keys ``resource_id``, ``content``,
                   and ``metadata``.

    Returns:
        Mapping from resource_id to chunk count.
    """
    results: dict[str, int] = {}
    for res in resources:
        rid = res["resource_id"]
        try:
            count = await index_resource(
                resource_id=rid,
                content=res["content"],
                metadata=res.get("metadata", {}),
            )
            results[rid] = count
        except Exception:
            logger.exception("Failed to index resource %s", rid)
            results[rid] = 0
    return results
