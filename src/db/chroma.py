"""ChromaDB embedded PersistentClient and collection helpers."""

from __future__ import annotations

from typing import Any

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.api.types import EmbeddingFunction

from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Client & Embedding Singletons ────────────────────────────────

_client: ClientAPI | None = None
_embedding_fn: EmbeddingFunction | None = None

# Collection names (defined in docs/DATABASE.md §4)
TEACHING_RESOURCES = "teaching_resources"
LESSON_PLANS = "lesson_plans"
DIALOGUE_SUMMARIES = "dialogue_summaries"
KNOWLEDGE_TOPICS = "knowledge_topics"
QUESTION_BANK = "question_bank"


def _build_embedding_fn() -> EmbeddingFunction:
    """Build a ChromaDB-compatible embedding function from settings.

    Tries local SentenceTransformer first; falls back to OpenAI-compatible API.
    """
    settings = get_settings()

    if settings.embedding_provider == "local":
        try:
            from chromadb.utils.embedding_functions import (
                SentenceTransformerEmbeddingFunction,
            )
            ef = SentenceTransformerEmbeddingFunction(
                model_name=settings.embedding_model,
            )
            logger.info("ChromaDB embedding: local SentenceTransformer (%s)", settings.embedding_model)
            return ef
        except (ImportError, Exception) as exc:
            logger.warning(
                "Failed to load local embedding model (%s); falling back to API: %s",
                settings.embedding_model, exc,
            )

    # Fallback: OpenAI-compatible API (DeepSeek, etc.)
    from chromadb.utils.embedding_functions import OpenAIEmbeddingFunction

    api_key = settings.embedding_api_key or settings.llm_api_key
    api_base = settings.embedding_base_url or settings.llm_base_url
    model_name = settings.embedding_api_model

    ef = OpenAIEmbeddingFunction(
        api_key=api_key,
        api_base=api_base,
        model_name=model_name,
    )
    logger.info("ChromaDB embedding: API (%s @ %s)", model_name, api_base)
    return ef


def get_embedding_fn() -> EmbeddingFunction:
    """Return the cached embedding function (call after init_chroma)."""
    if _embedding_fn is None:
        raise RuntimeError("ChromaDB not initialised. Call init_chroma() first.")
    return _embedding_fn


def get_chroma_client() -> ClientAPI:
    """Return the ChromaDB PersistentClient (call after init_chroma)."""
    if _client is None:
        raise RuntimeError("ChromaDB not initialised. Call init_chroma() first.")
    return _client


def init_chroma() -> None:
    """Create the PersistentClient, build embedding function, and ensure collections exist."""
    global _client, _embedding_fn  # noqa: PLW0603
    settings = get_settings()
    persist_path = str(settings.chroma_persist_path)
    settings.chroma_persist_path.mkdir(parents=True, exist_ok=True)

    _client = chromadb.PersistentClient(path=persist_path)
    _embedding_fn = _build_embedding_fn()

    # Pre-create collections with cosine similarity + explicit embedding
    for name in (TEACHING_RESOURCES, LESSON_PLANS, DIALOGUE_SUMMARIES, KNOWLEDGE_TOPICS, QUESTION_BANK):
        _client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=_embedding_fn,
        )

    # Warm up embedding API connection (SiliconFlow first call ~10s for TCP+TLS)
    try:
        _embedding_fn(input=["warmup"])
        logger.info("Embedding API connection warmed up")
    except Exception as exc:
        logger.warning("Embedding warmup failed (non-fatal): %s", exc)


def close_chroma() -> None:
    """Release the ChromaDB client reference."""
    global _client, _embedding_fn  # noqa: PLW0603
    _client = None
    _embedding_fn = None


def get_collection(name: str) -> Collection:
    """Get a ChromaDB collection by name with the project embedding function."""
    return get_chroma_client().get_collection(
        name=name,
        embedding_function=get_embedding_fn(),
    )


def get_all_documents(
    collection_name: str,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Get all documents from a collection.

    Args:
        collection_name: Name of the ChromaDB collection.

    Returns:
        Tuple of (ids, documents, metadatas).
    """
    collection = get_collection(collection_name)
    result = collection.get(include=["documents", "metadatas"])
    ids: list[str] = result.get("ids", [])
    documents: list[str] = result.get("documents", []) or [""] * len(ids)
    metadatas: list[dict[str, Any]] = result.get("metadatas", []) or [{}] * len(ids)
    return ids, documents, metadatas
