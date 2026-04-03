"""RAG retrieval evaluation metrics."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

# Cosine similarity threshold for semantic matching
_SEMANTIC_THRESHOLD = 0.65


@dataclass
class RetrievalMetrics:
    """Metrics for a single retrieval evaluation."""

    recall: float = 0.0
    precision: float = 0.0
    mrr: float = 0.0
    ndcg_at_5: float = 0.0
    keyword_recall: float = 0.0
    semantic_recall: float = 0.0
    combined_recall: float = 0.0


def _fuzzy_contains(text: str, keyword: str) -> bool:
    """Check if *keyword* appears in *text* after stripping punctuation/spaces."""
    clean_text = re.sub(r'[\s\u3000·.，。、\-]', '', text.lower())
    clean_kw = re.sub(r'[\s\u3000·.，。、\-]', '', keyword.lower())
    return clean_kw in clean_text


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    a_arr, b_arr = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    dot = float(np.dot(a_arr, b_arr))
    norm = float(np.linalg.norm(a_arr) * np.linalg.norm(b_arr))
    return dot / norm if norm > 0 else 0.0


class RAGEvaluator:
    """Evaluate RAG retrieval quality based on keyword + semantic matching."""

    @staticmethod
    def evaluate_retrieval(
        retrieved_texts: list[str],
        golden_keywords: list[str],
        query: str = "",
        embedding_func: Callable[[list[str]], list[list[float]]] | None = None,
    ) -> RetrievalMetrics:
        """Evaluate retrieval results against golden keywords.

        Uses fuzzy keyword matching and optional semantic similarity (cosine)
        for dual scoring.  When *embedding_func* is ``None``, behaviour is
        identical to the original keyword-only evaluator (backward compatible).

        Args:
            retrieved_texts: List of retrieved chunk texts (ordered by rank).
            golden_keywords: List of keywords that should appear in relevant chunks.
            query: The original query string (used for semantic chunk scoring).
            embedding_func: Batch embedding function ``list[str] -> list[list[float]]``.

        Returns:
            RetrievalMetrics with recall, precision, MRR, nDCG@5, and breakdown.
        """
        if not golden_keywords:
            return RetrievalMetrics()

        num_keywords = len(golden_keywords)
        num_docs = len(retrieved_texts)

        # ------------------------------------------------------------------
        # 1. Fuzzy keyword matching (chunk-level & keyword-level)
        # ------------------------------------------------------------------
        kw_chunk_hits: list[bool] = []
        for text in retrieved_texts:
            hit = any(_fuzzy_contains(text, kw) for kw in golden_keywords)
            kw_chunk_hits.append(hit)

        kw_found = sum(
            1 for kw in golden_keywords
            if any(_fuzzy_contains(t, kw) for t in retrieved_texts)
        )
        keyword_recall = kw_found / num_keywords

        # ------------------------------------------------------------------
        # 2. Semantic similarity matching (if embedding_func provided)
        # ------------------------------------------------------------------
        sem_chunk_hits: list[bool] = [False] * num_docs
        sem_kw_found = 0

        if embedding_func and retrieved_texts and query:
            # Batch embed: [query, *golden_keywords, *doc_snippets]
            # Replace empty texts with placeholder to avoid API errors
            doc_snippets = [t[:512] if t.strip() else " " for t in retrieved_texts]
            all_texts = [query] + golden_keywords + doc_snippets
            all_embs = embedding_func(all_texts)

            query_emb = all_embs[0]
            kw_embs = all_embs[1: 1 + num_keywords]
            doc_embs = all_embs[1 + num_keywords:]

            # Chunk-level: query vs each doc
            for i, doc_emb in enumerate(doc_embs):
                sim = _cosine_similarity(query_emb, doc_emb)
                if sim >= _SEMANTIC_THRESHOLD:
                    sem_chunk_hits[i] = True

            # Keyword-level: each keyword vs any doc
            for kw_emb in kw_embs:
                if any(
                    _cosine_similarity(kw_emb, d) >= _SEMANTIC_THRESHOLD
                    for d in doc_embs
                ):
                    sem_kw_found += 1

        semantic_recall = sem_kw_found / num_keywords if num_keywords else 0.0

        # ------------------------------------------------------------------
        # 3. Combined (OR) judgements
        # ------------------------------------------------------------------
        combined_chunk_hits = [
            k or s for k, s in zip(kw_chunk_hits, sem_chunk_hits, strict=False)
        ]

        combined_kw_found = 0
        if embedding_func and retrieved_texts and query:
            for idx, kw in enumerate(golden_keywords):
                if any(_fuzzy_contains(t, kw) for t in retrieved_texts):
                    combined_kw_found += 1
                elif any(
                    _cosine_similarity(kw_embs[idx], d) >= _SEMANTIC_THRESHOLD
                    for d in doc_embs
                ):
                    combined_kw_found += 1
        else:
            combined_kw_found = kw_found

        combined_recall = combined_kw_found / num_keywords

        # ------------------------------------------------------------------
        # 4. Compute final metrics based on combined judgements
        # ------------------------------------------------------------------
        total_hits = sum(combined_chunk_hits)
        precision = total_hits / num_docs if num_docs else 0.0

        # MRR: reciprocal rank of first combined hit
        mrr = 0.0
        for i, hit in enumerate(combined_chunk_hits):
            if hit:
                mrr = 1.0 / (i + 1)
                break

        ndcg_at_5 = _compute_ndcg(combined_chunk_hits, k=5)

        return RetrievalMetrics(
            recall=round(combined_recall, 4),
            precision=round(precision, 4),
            mrr=round(mrr, 4),
            ndcg_at_5=round(ndcg_at_5, 4),
            keyword_recall=round(keyword_recall, 4),
            semantic_recall=round(semantic_recall, 4),
            combined_recall=round(combined_recall, 4),
        )


def _compute_ndcg(hits: list[bool], k: int = 5) -> float:
    """Compute normalized discounted cumulative gain at k.

    Args:
        hits: Boolean list indicating relevant positions.
        k: Cutoff rank.

    Returns:
        nDCG@k score in [0, 1].
    """
    dcg = 0.0
    for i in range(min(k, len(hits))):
        if hits[i]:
            dcg += 1.0 / math.log2(i + 2)  # i+2 because log2(1) = 0

    # Ideal DCG: all hits at top positions
    num_relevant = sum(hits[:k])
    idcg = sum(1.0 / math.log2(i + 2) for i in range(num_relevant))

    return dcg / idcg if idcg > 0 else 0.0
