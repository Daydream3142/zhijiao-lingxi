"""Diagnose golden set keyword coverage against ChromaDB chunks.

Loads all 30 cases from rag_golden_set.json, fetches all documents from
the ChromaDB teaching_resources collection, and checks whether each
golden_chunk_keyword appears (fuzzy) in at least one chunk.

Output goes to terminal only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db.chroma import init_chroma, get_all_documents, TEACHING_RESOURCES


# ── Fuzzy matching (same logic as rag_evaluator) ────────────────────
def _fuzzy_contains(text: str, keyword: str) -> bool:
    clean_text = re.sub(r"[\s\u3000·.，。、\-]", "", text.lower())
    clean_kw = re.sub(r"[\s\u3000·.，。、\-]", "", keyword.lower())
    return clean_kw in clean_text


def main() -> None:
    # 1. Load golden set
    golden_path = Path(__file__).resolve().parents[1] / "data" / "eval" / "rag_golden_set.json"
    with open(golden_path, encoding="utf-8") as f:
        cases: list[dict] = json.load(f)
    print(f"Loaded {len(cases)} cases from golden set.\n")

    # 2. Get all chunks from ChromaDB
    init_chroma()
    ids, documents, _metas = get_all_documents(TEACHING_RESOURCES)
    print(f"ChromaDB '{TEACHING_RESOURCES}' contains {len(documents)} chunks.\n")

    # 3. Per-keyword analysis
    total_keywords = 0
    never_hit_keywords: list[str] = []
    case_stats: list[dict] = []  # {id, query, total, hits, rate}

    print("=" * 90)
    print(f"{'Case':>5} | {'Keyword':<20} | {'Hits':>5} | Example chunk (first 100 chars)")
    print("-" * 90)

    for case in cases:
        case_id = case["id"]
        keywords = case.get("golden_chunk_keywords", [])
        case_hits = 0

        for kw in keywords:
            total_keywords += 1
            hit_chunks: list[str] = []
            for doc in documents:
                if doc and _fuzzy_contains(doc, kw):
                    hit_chunks.append(doc)

            hit_count = len(hit_chunks)
            if hit_count == 0:
                never_hit_keywords.append(f"{case_id}:{kw}")
            else:
                case_hits += 1

            snippet = hit_chunks[0][:100].replace("\n", " ") if hit_chunks else "(none)"
            print(f"{case_id:>5} | {kw:<20} | {hit_count:>5} | {snippet}")

        rate = case_hits / len(keywords) if keywords else 0.0
        case_stats.append({
            "id": case_id,
            "query": case["query"][:40],
            "total": len(keywords),
            "hits": case_hits,
            "rate": rate,
        })

    # 4. Summary
    print("\n" + "=" * 90)
    print("SUMMARY")
    print("=" * 90)
    print(f"Total keywords:        {total_keywords}")
    print(f"Never-hit keywords:    {len(never_hit_keywords)}")
    if never_hit_keywords:
        print("  List:")
        for item in never_hit_keywords:
            print(f"    - {item}")

    low_rate = [c for c in case_stats if c["rate"] < 0.3]
    print(f"\nCases with hit rate < 30%:  {len(low_rate)}")
    if low_rate:
        for c in low_rate:
            print(f"  {c['id']}  rate={c['rate']:.0%}  ({c['hits']}/{c['total']})  {c['query']}")

    print()


if __name__ == "__main__":
    main()
