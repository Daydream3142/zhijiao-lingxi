"""RAG Retriever: semantic search + BM25 sparse search + graph recommend + RRF fusion + rerank + query processing."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import jieba
from rank_bm25 import BM25Okapi

from src.db.chroma import TEACHING_RESOURCES, get_collection
from src.db.neo4j_client import execute_query
from src.rag.indexer import generate_embeddings
from src.utils.logger import get_logger

logger = get_logger(__name__)


# ── RetrievalConfig ─────────────────────────────────────────


@dataclass
class RetrievalConfig:
    """Configuration for a retrieval pipeline run."""

    enable_bm25: bool = False
    enable_graph: bool = True
    enable_rrf: bool = False
    enable_rerank: bool = False       # Batch 2: API/LLM reranking
    enable_query_rewrite: bool = False # Batch 2: query rewriting + HyDE
    enable_hyde: bool = False          # Batch 2: HyDE (controlled separately)
    enable_crag: bool = False          # Batch 6 placeholder
    label: str = ""


# Pre-defined configs for evaluation
EVAL_CONFIGS: dict[str, RetrievalConfig] = {
    "v0_baseline": RetrievalConfig(
        enable_bm25=False,
        enable_graph=True,
        enable_rrf=False,
        label="V0: Dense + Graph (weighted merge)",
    ),
    "v1_hybrid": RetrievalConfig(
        enable_bm25=True,
        enable_graph=True,
        enable_rrf=True,
        label="V1: Dense + BM25 + Graph (RRF)",
    ),
    "v1_dense_only": RetrievalConfig(
        enable_bm25=False,
        enable_graph=False,
        enable_rrf=False,
        label="V1 ablation: Dense only",
    ),
    "v1_dense_bm25": RetrievalConfig(
        enable_bm25=True,
        enable_graph=False,
        enable_rrf=True,
        label="V1 ablation: Dense + BM25 (no graph)",
    ),
    "v2_rerank": RetrievalConfig(
        enable_bm25=True,
        enable_graph=True,
        enable_rrf=True,
        enable_rerank=True,
        label="V2: Hybrid + Rerank",
    ),
    "v3_rewrite": RetrievalConfig(
        enable_bm25=True,
        enable_graph=True,
        enable_rrf=True,
        enable_rerank=True,
        enable_query_rewrite=True,
        enable_hyde=True,
        label="V3: Hybrid + Rerank + Query Rewrite + HyDE",
    ),
}


# ── BM25 Sparse Retriever ──────────────────────────────────


class BM25Retriever:
    """BM25Okapi-based sparse retriever with jieba Chinese tokenization."""

    def __init__(self) -> None:
        self._index: BM25Okapi | None = None
        self._doc_ids: list[str] = []
        self._corpus: list[list[str]] = []
        self._doc_texts: list[str] = []
        self._doc_metadatas: list[dict[str, Any]] = []

    def build_index(
        self,
        doc_ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        """Build BM25 index from full document corpus.

        Args:
            doc_ids: Chunk IDs from ChromaDB.
            documents: Corresponding document texts.
            metadatas: Optional per-document metadata dicts.
        """
        import pathlib
        dict_path = pathlib.Path("data/jieba_user_dict.txt")
        if dict_path.exists():
            jieba.load_userdict(str(dict_path))
            logger.info("Loaded jieba user dict from %s", dict_path)

        self._doc_ids = list(doc_ids)
        self._doc_texts = list(documents)
        self._doc_metadatas = list(metadatas) if metadatas else [{}] * len(doc_ids)
        self._corpus = [list(jieba.lcut(doc)) for doc in documents]

        if self._corpus:
            self._index = BM25Okapi(self._corpus)
            logger.info("BM25 index built: %d documents", len(self._corpus))
        else:
            logger.warning("BM25 index: empty corpus, index not built")

    def search(self, query: str, top_k: int = 20) -> list[dict[str, Any]]:
        """Search BM25 index.

        Args:
            query: Natural-language query text.
            top_k: Maximum results to return.

        Returns:
            List of result dicts matching semantic_search() format.
        """
        if self._index is None or not self._corpus:
            return []

        tokens = list(jieba.lcut(query))
        scores = self._index.get_scores(tokens)

        # Get top-k indices by score
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[:top_k]

        results: list[dict[str, Any]] = []
        for idx, score in ranked:
            if score <= 0:
                continue
            doc_id = self._doc_ids[idx]
            meta = self._doc_metadatas[idx] if idx < len(self._doc_metadatas) else {}
            results.append({
                "chunk_id": doc_id,
                "resource_id": meta.get("resource_id", doc_id.rsplit("_chunk_", 1)[0]),
                "text": self._doc_texts[idx],
                "score": float(score),
                "metadata": meta,
                "source": "bm25",
            })

        return results

    def add_documents(
        self,
        doc_ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        """Incrementally add documents and rebuild the BM25 index.

        Args:
            doc_ids: New chunk IDs.
            documents: New document texts.
            metadatas: Optional per-document metadata dicts.
        """
        new_metadatas = list(metadatas) if metadatas else [{}] * len(doc_ids)
        self._doc_ids.extend(doc_ids)
        self._doc_texts.extend(documents)
        self._doc_metadatas.extend(new_metadatas)
        new_tokenized = [list(jieba.lcut(doc)) for doc in documents]
        self._corpus.extend(new_tokenized)

        if self._corpus:
            self._index = BM25Okapi(self._corpus)
            logger.info("BM25 index rebuilt: %d documents (added %d)", len(self._corpus), len(doc_ids))


# Module-level singleton
_bm25_retriever = BM25Retriever()


async def init_bm25_index() -> None:
    """Initialize the BM25 index from ChromaDB data. Call during app startup."""
    from src.db.chroma import get_all_documents

    try:
        ids, documents, metadatas = get_all_documents(TEACHING_RESOURCES)
        if ids:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                None, lambda: _bm25_retriever.build_index(ids, documents, metadatas),
            )
        else:
            logger.info("BM25 init: no documents in %s, skipping", TEACHING_RESOURCES)
    except Exception:
        logger.exception("Failed to initialize BM25 index")


def get_bm25_retriever() -> BM25Retriever:
    """Return the module-level BM25 retriever singleton."""
    return _bm25_retriever


# ── Semantic search (ChromaDB) ───────────────────────────────


def semantic_search(
    query: str,
    *,
    top_k: int = 20,
    filters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Vector similarity search against the teaching_resources collection.

    Args:
        query: Natural-language query text.
        top_k: Maximum number of results.
        filters: Optional ChromaDB ``where`` filter dict.

    Returns:
        List of result dicts with keys: resource_id, text, score, metadata.
    """
    try:
        embeddings = generate_embeddings([query])
    except Exception:
        logger.exception("Embedding generation failed for query")
        return []
    if not embeddings:
        return []

    collection = get_collection(TEACHING_RESOURCES)

    kwargs: dict[str, Any] = {
        "query_embeddings": embeddings,
        "n_results": top_k,
    }
    if filters:
        kwargs["where"] = filters

    raw = collection.query(**kwargs)

    results: list[dict[str, Any]] = []
    if not raw or not raw.get("ids"):
        return results

    ids = raw["ids"][0]
    documents = raw["documents"][0] if raw.get("documents") else [""] * len(ids)
    distances = raw["distances"][0] if raw.get("distances") else [1.0] * len(ids)
    metadatas = raw["metadatas"][0] if raw.get("metadatas") else [{}] * len(ids)

    for i, doc_id in enumerate(ids):
        # ChromaDB cosine distance -> similarity score (1 - distance)
        score = max(0.0, 1.0 - distances[i])
        meta = metadatas[i] if metadatas[i] else {}
        results.append({
            "chunk_id": doc_id,
            "resource_id": meta.get("resource_id", doc_id.rsplit("_chunk_", 1)[0]),
            "text": documents[i],
            "score": score,
            "metadata": meta,
            "source": "semantic",
        })

    return results


# ── Graph recommend (Neo4j) ──────────────────────────────────


async def graph_recommend(
    knowledge_point_ids: list[str],
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Retrieve resources linked to given knowledge points via Neo4j graph.

    Traverses ``(Topic)-[:RELATED_RESOURCE]->(Resource)`` relationships,
    ordered by relevance_score descending.

    Args:
        knowledge_point_ids: List of Topic IDs (e.g. ["TP004", "TP005"]).
        limit: Maximum number of results.

    Returns:
        List of result dicts with keys: resource_id, score, metadata, source.
    """
    if not knowledge_point_ids:
        return []

    cypher = """
    UNWIND $topic_ids AS tid
    MATCH (t:Topic {topic_id: tid})-[rel:RELATED_RESOURCE]->(r:Resource)
    RETURN DISTINCT r.resource_id AS resource_id,
           r.title AS title,
           r.type AS resource_type,
           r.format AS format,
           r.source AS source,
           r.rating AS rating,
           rel.relevance_score AS relevance_score,
           rel.usage_scenario AS usage_scenario,
           collect(DISTINCT t.topic_id) AS topic_ids
    ORDER BY relevance_score DESC
    LIMIT $limit
    """
    records = await execute_query(cypher, {
        "topic_ids": knowledge_point_ids,
        "limit": limit,
    })

    results: list[dict[str, Any]] = []
    for rec in records:
        # Normalise relevance_score (stored as 0-100 int) to 0-1 float
        raw_score = rec.get("relevance_score", 0) or 0
        score = min(raw_score / 100.0, 1.0)
        results.append({
            "resource_id": rec["resource_id"],
            "score": score,
            "metadata": {
                "title": rec.get("title", ""),
                "resource_type": rec.get("resource_type", ""),
                "format": rec.get("format", ""),
                "source": rec.get("source", ""),
                "rating": rec.get("rating", 0.0),
                "usage_scenario": rec.get("usage_scenario", ""),
                "knowledge_points": rec.get("topic_ids", []),
            },
            "source": "graph",
        })

    return results


# ── RRF Fusion ──────────────────────────────────────────────


def reciprocal_rank_fusion(
    *result_lists: list[dict[str, Any]],
    k: int = 60,
) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion: score = sum(1 / (k + rank_i)).

    Merges multiple ranked result lists by resource_id. Returns the same
    format as ``_legacy_weighted_merge()``: resource_id, score, text,
    metadata, sources.

    Args:
        *result_lists: Variable number of ranked result lists.
        k: RRF constant (default 60, standard value from the original paper).

    Returns:
        Fused and sorted list of results.
    """
    # resource_id -> {rrf_score, best_text, metadata, sources}
    fused: dict[str, dict[str, Any]] = {}

    for result_list in result_lists:
        if not result_list:
            continue
        for rank, item in enumerate(result_list):
            rid = item["resource_id"]
            rrf_score = 1.0 / (k + rank + 1)  # rank is 0-based, so rank+1

            if rid not in fused:
                fused[rid] = {
                    "rrf_score": 0.0,
                    "text": "",
                    "metadata": {},
                    "sources": set(),
                }

            fused[rid]["rrf_score"] += rrf_score
            source = item.get("source", "unknown")
            fused[rid]["sources"].add(source)

            # Prefer semantic text (richer content from chunks)
            if source == "semantic" or not fused[rid]["text"]:
                text = item.get("text", "")
                if text:
                    fused[rid]["text"] = text

            # Merge metadata
            item_meta = item.get("metadata", {})
            for mk, mv in item_meta.items():
                if mv and not fused[rid]["metadata"].get(mk):
                    fused[rid]["metadata"][mk] = mv

    # Convert to list and sort by RRF score
    results: list[dict[str, Any]] = []
    for rid, data in fused.items():
        results.append({
            "resource_id": rid,
            "score": round(data["rrf_score"], 6),
            "text": data["text"],
            "metadata": data["metadata"],
            "sources": data["sources"],
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


# ── Legacy Weighted Merge (V0 baseline) ─────────────────────


def _legacy_weighted_merge(
    semantic_results: list[dict[str, Any]],
    graph_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge and deduplicate results from semantic and graph sources.

    For each resource_id, takes the **best** score from each source
    (not cumulative across chunks), then combines with weights:
    semantic=0.6, graph=0.4.  Final score is always in [0, 1].

    Returns:
        Deduplicated list sorted by combined score descending.
    """
    SEMANTIC_WEIGHT = 0.6
    GRAPH_WEIGHT = 0.4

    # Per-resource best score from each source
    best_semantic: dict[str, dict[str, Any]] = {}  # rid -> {score, text, metadata}
    best_graph: dict[str, dict[str, Any]] = {}     # rid -> {score, metadata}

    for item in semantic_results:
        rid = item["resource_id"]
        if rid not in best_semantic or item["score"] > best_semantic[rid]["score"]:
            best_semantic[rid] = {
                "score": item["score"],
                "text": item.get("text", ""),
                "metadata": item.get("metadata", {}),
            }

    for item in graph_results:
        rid = item["resource_id"]
        if rid not in best_graph or item["score"] > best_graph[rid]["score"]:
            best_graph[rid] = {
                "score": item["score"],
                "metadata": item.get("metadata", {}),
            }

    all_rids = set(best_semantic) | set(best_graph)
    results: list[dict[str, Any]] = []
    for rid in all_rids:
        sem = best_semantic.get(rid)
        gra = best_graph.get(rid)
        score = (sem["score"] * SEMANTIC_WEIGHT if sem else 0.0) \
              + (gra["score"] * GRAPH_WEIGHT if gra else 0.0)
        sources: set[str] = set()
        if sem:
            sources.add("semantic")
        if gra:
            sources.add("graph")
        metadata = (sem or gra or {}).get("metadata", {})
        # Merge graph metadata into semantic metadata for richer info
        if sem and gra:
            for mk, mv in gra["metadata"].items():
                if mv and not metadata.get(mk):
                    metadata[mk] = mv
        results.append({
            "resource_id": rid,
            "score": round(score, 4),
            "text": sem["text"] if sem else "",
            "metadata": metadata,
            "sources": sources,
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


# ── Reranker ─────────────────────────────────────────────────


class Reranker:
    """Rerank merged results using API reranker with LLM fallback."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def rerank(
        self,
        query: str,
        results: list[dict[str, Any]],
        top_k: int = 10,
    ) -> list[dict[str, Any]]:
        """Rerank results by relevance to query.

        Tries SiliconFlow bge-reranker API first; falls back to LLM listwise
        reranking if the API is unavailable.

        Args:
            query: Original user query.
            results: Merged result dicts (must have 'text' and 'resource_id').
            top_k: Maximum results to return after reranking.

        Returns:
            Reranked and truncated result list.
        """
        if not results:
            return results

        # Ensure all results have text content
        results = await self._ensure_texts(results)

        # Filter out results with no text (can't rerank without content)
        scorable = [r for r in results if r.get("text")]
        unscorable = [r for r in results if not r.get("text")]

        if not scorable:
            return results[:top_k]

        try:
            reranked = await self._api_rerank(query, scorable, top_k)
            logger.info("API rerank: %d -> %d results", len(scorable), len(reranked))
        except Exception as e:
            logger.warning("API rerank failed (%s), falling back to LLM rerank", e)
            try:
                reranked = await self._llm_rerank(query, scorable, top_k)
                logger.info("LLM rerank fallback: %d -> %d results", len(scorable), len(reranked))
            except Exception as llm_err:
                logger.warning("LLM rerank also failed (%s), returning original order", llm_err)
                return results[:top_k]

        # Append unscorable at the end (they had no text)
        if unscorable and len(reranked) < top_k:
            reranked.extend(unscorable[:top_k - len(reranked)])

        return reranked[:top_k]

    async def _api_rerank(
        self,
        query: str,
        results: list[dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        """Rerank using SiliconFlow bge-reranker-v2-m3 API.

        Args:
            query: User query.
            results: Results with text.
            top_k: Max to return.

        Returns:
            Reranked results.
        """
        from src.config.settings import get_settings
        settings = get_settings()

        documents = [r["text"][:500] for r in results]  # Truncate for API limits

        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)

        resp = await self._client.post(
            settings.rerank_api_url,
            headers={
                "Authorization": f"Bearer {settings.embedding_api_key or settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.rerank_model,
                "query": query,
                "documents": documents,
                "top_n": min(top_k, len(documents)),
                "return_documents": False,
            },
        )
        resp.raise_for_status()
        data = resp.json()

        # API returns {"results": [{"index": int, "relevance_score": float}, ...]}
        api_results = data.get("results", [])
        api_results.sort(key=lambda x: x["relevance_score"], reverse=True)

        reranked: list[dict[str, Any]] = []
        for item in api_results[:top_k]:
            idx = item["index"]
            if 0 <= idx < len(results):
                entry = dict(results[idx])
                entry["rerank_score"] = item["relevance_score"]
                reranked.append(entry)

        return reranked

    async def _llm_rerank(
        self,
        query: str,
        results: list[dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        """LLM listwise reranking fallback.

        Asks the LLM to rank document indices by relevance.

        Args:
            query: User query.
            results: Results with text.
            top_k: Max to return.

        Returns:
            Reranked results.
        """
        from src.agents.llm import invoke_with_fallback
        from langchain_core.messages import HumanMessage, SystemMessage

        # Limit to 15 candidates to fit context
        candidates = results[:15]
        doc_list = "\n".join(
            f"[{i}] {r['text'][:200]}" for i, r in enumerate(candidates)
        )

        messages = [
            SystemMessage(content="你是一个文档相关性排序专家。给定用户查询和候选文档列表，返回按相关性从高到低排列的文档索引号（JSON数组）。只返回JSON数组，不要其他内容。"),
            HumanMessage(content=f"查询: {query}\n\n候选文档:\n{doc_list}\n\n请返回按相关性排序的索引号JSON数组（如 [2, 0, 5, 1]）:"),
        ]

        response = await invoke_with_fallback(messages, task_type="intent")
        content = response.content.strip()

        # Parse JSON array from response
        # Handle potential markdown code blocks
        if "```" in content:
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
            content = content.strip()

        indices = json.loads(content)
        if not isinstance(indices, list):
            raise ValueError(f"Expected list, got {type(indices)}")

        reranked: list[dict[str, Any]] = []
        seen: set[int] = set()
        for idx in indices:
            if isinstance(idx, int) and 0 <= idx < len(candidates) and idx not in seen:
                seen.add(idx)
                reranked.append(candidates[idx])
                if len(reranked) >= top_k:
                    break

        return reranked

    async def _ensure_texts(self, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Ensure all results have text content, fetching from ChromaDB if missing.

        Args:
            results: Result dicts that may be missing 'text'.

        Returns:
            Results with text populated where possible.
        """
        missing_ids = []
        missing_indices = []
        for i, r in enumerate(results):
            if not r.get("text") and r.get("chunk_id"):
                missing_ids.append(r["chunk_id"])
                missing_indices.append(i)

        if not missing_ids:
            return results

        try:
            collection = get_collection(TEACHING_RESOURCES)
            fetched = collection.get(ids=missing_ids, include=["documents"])
            if fetched and fetched.get("ids"):
                id_to_doc = dict(zip(fetched["ids"], fetched["documents"]))
                for idx, chunk_id in zip(missing_indices, missing_ids):
                    if chunk_id in id_to_doc:
                        results[idx] = dict(results[idx])
                        results[idx]["text"] = id_to_doc[chunk_id]
        except Exception:
            logger.warning("Failed to fetch missing texts from ChromaDB")

        return results


# Module-level singleton
_reranker = Reranker()


# ── QueryProcessor ───────────────────────────────────────────


class QueryProcessor:
    """Pre-process queries: rewrite vague queries and generate HyDE documents."""

    # Common technical terms in the course domain
    _TECHNICAL_TERMS = {
        "伦理", "工程伦理", "职业素养", "职业道德", "工程师", "责任",
        "安全", "质量", "可持续", "法规", "标准", "规范", "知识产权",
        "案例", "风险", "环境", "利益相关者", "决策", "专业",
        "whistleblowing", "negligence", "liability",
    }

    async def process(
        self,
        query: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Process a query: optionally rewrite and generate HyDE doc.

        Args:
            query: Original user query.
            context: Optional context (chapter, topic_ids, etc.).

        Returns:
            Dict with keys: rewritten_query, hyde_doc, queries.
            'queries' is a list of query strings to search with.
        """
        result: dict[str, Any] = {
            "rewritten_query": query,
            "hyde_doc": None,
            "queries": [query],
        }

        # Rewrite vague/short queries
        if self._should_rewrite(query):
            try:
                rewritten = await self._rewrite(query, context)
                if rewritten and rewritten != query:
                    result["rewritten_query"] = rewritten
                    result["queries"] = [rewritten]
                    logger.info("Query rewritten: '%s' -> '%s'", query, rewritten)
            except Exception as e:
                logger.warning("Query rewrite failed: %s", e)

        # Generate HyDE for short queries without technical terms
        if not self._has_technical_terms(query) and len(query) < 20:
            try:
                hyde_doc = await self._generate_hyde(query, context)
                if hyde_doc:
                    result["hyde_doc"] = hyde_doc
                    logger.info("HyDE generated for query: '%s' (len=%d)", query, len(hyde_doc))
            except Exception as e:
                logger.warning("HyDE generation failed: %s", e)

        return result

    def _should_rewrite(self, query: str) -> bool:
        """Determine if a query would benefit from rewriting.

        Args:
            query: Original query string.

        Returns:
            True if the query is vague or too short.
        """
        # Very short queries
        if len(query) < 8:
            return True
        # Vague patterns
        vague_patterns = ["找点", "有没有", "来点", "搜一下", "给我", "关于", "什么是"]
        return any(p in query for p in vague_patterns)

    async def _rewrite(
        self,
        query: str,
        context: dict[str, Any] | None = None,
    ) -> str:
        """Rewrite a vague query into a more precise search query.

        Args:
            query: Original vague query.
            context: Optional context for grounding.

        Returns:
            Rewritten query string.
        """
        from src.agents.llm import invoke_with_fallback
        from langchain_core.messages import HumanMessage, SystemMessage

        context_hint = ""
        if context:
            chapter = context.get("chapter", "")
            topics = context.get("topic_ids", [])
            if chapter:
                context_hint += f"当前章节: {chapter}\n"
            if topics:
                context_hint += f"相关知识点: {', '.join(topics)}\n"

        messages = [
            SystemMessage(content=(
                "你是一个教学资源检索查询优化专家。"
                "将用户的模糊查询改写为精确的检索语句，保持简洁（15-30字）。"
                "领域是《工程师职业素养》课程。只返回改写后的查询，不要解释。"
            )),
            HumanMessage(content=f"{context_hint}原始查询: {query}\n改写后的查询:"),
        ]

        response = await invoke_with_fallback(messages, task_type="rewrite")
        return response.content.strip().strip('"').strip("'")

    async def _generate_hyde(
        self,
        query: str,
        context: dict[str, Any] | None = None,
    ) -> str:
        """Generate a hypothetical document (HyDE) for the query.

        Args:
            query: Query to generate a hypothetical answer for.
            context: Optional context for grounding.

        Returns:
            Hypothetical document text (1-2 paragraphs).
        """
        from src.agents.llm import invoke_with_fallback
        from langchain_core.messages import HumanMessage, SystemMessage

        messages = [
            SystemMessage(content=(
                "你是《工程师职业素养》课程的教学专家。"
                "根据给定的查询，写一段假设性的教材内容（100-200字），"
                "就像它是教材中的一段内容。不要加标题或前缀。"
            )),
            HumanMessage(content=f"查询: {query}"),
        ]

        response = await invoke_with_fallback(messages, task_type="generation")
        return response.content.strip()

    def _has_technical_terms(self, query: str) -> bool:
        """Check if query contains domain-specific technical terms.

        Args:
            query: Query string to check.

        Returns:
            True if technical terms are found.
        """
        return any(term in query for term in self._TECHNICAL_TERMS)


# Module-level singleton
_query_processor = QueryProcessor()


# ── Precise-term detection ───────────────────────────────────

# Regex for English abbreviations (2+ uppercase letters), standard numbers
# (e.g. ISO 9001, IEEE 7000), and numeric codes (4+ digits).
_PRECISE_TERM_RE = re.compile(
    r'[A-Z]{2,}'           # English abbreviations: IEEE, NSPE, ABET, PDCA, ISO
    r'|ISO\s*\d+'          # ISO standards: ISO 9001, ISO45001
    r'|IEEE\s*\d+'         # IEEE standards: IEEE 7000
    r'|\b\d{4,}\b',        # Standalone numeric codes: 9001, 7000
)

# Chinese domain-specific proper nouns that benefit from BM25 exact matching
_PRECISE_CHINESE_TERMS = {
    "华盛顿协议", "GB/T", "工程师法",
    "朱兰三部曲", "ISO 45001",
}


def _has_precise_terms(query: str) -> bool:
    """Check if query contains precise technical terms that benefit from BM25.

    Detects English abbreviations, standard numbers, numeric codes, and
    Chinese domain-specific proper nouns.

    Args:
        query: Query string to check.

    Returns:
        True if precise terms are found.
    """
    if _PRECISE_TERM_RE.search(query):
        return True
    return any(term in query for term in _PRECISE_CHINESE_TERMS)


# ── Helpers ──────────────────────────────────────────────────


def _deduplicate_by_resource_id(
    primary: list[dict[str, Any]],
    secondary: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge secondary results into primary, deduplicating by resource_id.

    Args:
        primary: Primary result list (higher priority).
        secondary: Secondary results to append if not already present.

    Returns:
        Combined list with no duplicate resource_ids.
    """
    seen = {r["resource_id"] for r in primary}
    combined = list(primary)
    for r in secondary:
        if r["resource_id"] not in seen:
            seen.add(r["resource_id"])
            combined.append(r)
    return combined


# ── Main retrieve pipeline ──────────────────────────────────


async def retrieve(
    query: str,
    *,
    knowledge_point_ids: list[str] | None = None,
    top_k: int = 10,
    filters: dict[str, Any] | None = None,
    config: RetrievalConfig | None = None,
    context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Full retrieval pipeline: query processing + semantic + BM25 + graph + fusion + rerank.

    Args:
        query: Natural-language query for semantic search.
        knowledge_point_ids: Topic IDs for graph-based recommendation.
        top_k: Number of final results to return.
        filters: Optional ChromaDB where-filter for semantic search.
        config: Retrieval configuration. Defaults to hybrid (BM25+RRF enabled).
        context: Optional context dict (chapter, topic_ids) for query processing.

    Returns:
        Top-k fused results, each dict with keys:
        resource_id, score, text, metadata, sources.
    """
    if config is None:
        config = RetrievalConfig(
            enable_bm25=True,
            enable_graph=True,
            enable_rrf=True,
        )

    t0 = time.perf_counter()

    # 0. Query processing (rewrite + HyDE)
    search_query = query
    hyde_results: list[dict[str, Any]] = []

    if config.enable_query_rewrite:
        qp_result = await _query_processor.process(query, context=context)
        search_query = qp_result["rewritten_query"]

        # HyDE: search with hypothetical document embedding
        if config.enable_hyde and qp_result.get("hyde_doc"):
            try:
                loop = asyncio.get_running_loop()
                hyde_results = await loop.run_in_executor(
                    None, lambda: semantic_search(qp_result["hyde_doc"], top_k=10, filters=filters),
                )
                # Mark HyDE results
                for r in hyde_results:
                    r["source"] = "hyde"
                logger.info("HyDE search returned %d results", len(hyde_results))
            except Exception as e:
                logger.warning("HyDE search failed: %s", e)

    # Determine if query contains precise terms (controls BM25 participation)
    has_terms = _has_precise_terms(search_query)

    # 1. Dense semantic search (always executed)
    async def _semantic() -> list[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, lambda: semantic_search(search_query, top_k=20, filters=filters),
        )

    # 2. BM25 sparse search (only when config enables it AND query has precise terms)
    async def _bm25() -> list[dict[str, Any]]:
        if not config.enable_bm25 or not has_terms or _bm25_retriever._index is None:
            return []
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, lambda: _bm25_retriever.search(search_query, top_k=20),
        )

    # 3. Graph recommend (conditional)
    async def _graph() -> list[dict[str, Any]]:
        if not config.enable_graph or not knowledge_point_ids:
            return []
        try:
            return await graph_recommend(knowledge_point_ids, limit=20)
        except Exception as e:
            logger.warning("Graph recommend failed: %s", e)
            return []

    # Run all searches in parallel
    sem_results, sparse_results, graph_results = await asyncio.gather(
        _semantic(), _bm25(), _graph(),
    )

    # Merge HyDE results into semantic results (deduplicate by resource_id)
    if hyde_results:
        sem_results = _deduplicate_by_resource_id(sem_results, hyde_results)

    t_search = time.perf_counter()

    # 4. Conditional fusion: precise-term queries use BM25+RRF, others use weighted merge
    if config.enable_bm25 and has_terms and sparse_results:
        merged = reciprocal_rank_fusion(sem_results, sparse_results, graph_results)
        logger.info(
            "RAG search %.3fs — precise-term query, BM25+RRF: dense=%d bm25=%d graph=%d hyde=%d",
            t_search - t0, len(sem_results), len(sparse_results), len(graph_results), len(hyde_results),
        )
    else:
        merged = _legacy_weighted_merge(sem_results, graph_results)
        logger.info(
            "RAG search %.3fs — weighted merge: dense=%d graph=%d hyde=%d",
            t_search - t0, len(sem_results), len(graph_results), len(hyde_results),
        )

    # 5. Rerank (reorder results by relevance even if <= top_k)
    if config.enable_rerank and len(merged) > 1:
        merged = await _reranker.rerank(query, merged, top_k=top_k)

    # 6. CRAG placeholder (Batch 6)
    # if config.enable_crag: ...

    # 7. Take top_k
    final = merged[:top_k]
    total_ms = (time.perf_counter() - t0) * 1000
    logger.info("RAG retrieve total: %.0fms, %d results (from %d merged)", total_ms, len(final), len(merged))

    return final
