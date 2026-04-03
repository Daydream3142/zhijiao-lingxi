"""Evaluation dataset loading and filtering."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class EvalCase:
    """A single evaluation case."""

    id: str
    query: str
    context: dict[str, Any] = field(default_factory=dict)
    golden_chunk_keywords: list[str] = field(default_factory=list)
    golden_answer_keywords: list[str] = field(default_factory=list)
    difficulty: str = "medium"
    category: str = "factual"


class EvalDataset:
    """Load and manage evaluation cases from a JSON file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.cases: list[EvalCase] = []
        self._load()

    def _load(self) -> None:
        """Load evaluation cases from JSON file."""
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)

        for item in raw:
            self.cases.append(EvalCase(
                id=item["id"],
                query=item["query"],
                context=item.get("context", {}),
                golden_chunk_keywords=item.get("golden_chunk_keywords", []),
                golden_answer_keywords=item.get("golden_answer_keywords", []),
                difficulty=item.get("difficulty", "medium"),
                category=item.get("category", "factual"),
            ))

    def filter_by_category(self, category: str) -> list[EvalCase]:
        """Return cases matching the given category."""
        return [c for c in self.cases if c.category == category]

    @property
    def categories(self) -> list[str]:
        """Return unique categories in dataset."""
        return sorted(set(c.category for c in self.cases))
