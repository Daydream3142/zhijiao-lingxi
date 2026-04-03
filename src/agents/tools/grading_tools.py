"""Grading tools: rule-based objective grading and keyword extraction."""

from __future__ import annotations

import re
import unicodedata


def normalize_text(text: str) -> str:
    """Normalize text for comparison: lowercase, strip, NFKC, collapse whitespace."""
    t = unicodedata.normalize("NFKC", text.strip().lower())
    t = re.sub(r"\s+", " ", t)
    return t


# ── True/False normalization ─────────────────────────────────

_TRUE_SYNONYMS = frozenset({"正确", "对", "t", "true", "是", "√", "1"})
_FALSE_SYNONYMS = frozenset({"错误", "错", "f", "false", "否", "×", "0"})


def normalize_true_false(text: str) -> bool | None:
    """Normalize a true/false answer to a boolean.

    Args:
        text: The answer text.

    Returns:
        True, False, or None if unrecognizable.
    """
    norm = normalize_text(text)
    if norm in _TRUE_SYNONYMS:
        return True
    if norm in _FALSE_SYNONYMS:
        return False
    return None


def exact_match_grade(
    student_answer: str,
    correct_answer: str,
    max_score: int,
    *,
    question_type: str = "",
) -> tuple[float, bool]:
    """Grade an objective question by exact match.

    For choice questions: compares normalized single letter / multi-letter answers.
    For true_false questions: normalizes to boolean before comparing.
    For fill-in-the-blank: compares normalized text (case-insensitive).

    Args:
        student_answer: The student's answer text.
        correct_answer: The standard correct answer.
        max_score: Maximum score for this question.
        question_type: Optional question type hint (e.g. "true_false").

    Returns:
        (score, is_correct) tuple.
    """
    norm_student = normalize_text(student_answer)
    norm_correct = normalize_text(correct_answer)

    # True/False questions
    if question_type == "true_false":
        student_bool = normalize_true_false(student_answer)
        correct_bool = normalize_true_false(correct_answer)
        if student_bool is not None and correct_bool is not None:
            is_correct = student_bool == correct_bool
        else:
            is_correct = norm_student == norm_correct
        score = float(max_score) if is_correct else 0.0
        return score, is_correct

    # For choice: extract just the letter(s), e.g. "A" from "A. xxx"
    choice_pattern = re.compile(r"^([a-d]+)\.?")
    m_student = choice_pattern.match(norm_student)
    m_correct = choice_pattern.match(norm_correct)
    if m_student and m_correct:
        is_correct = sorted(m_student.group(1)) == sorted(m_correct.group(1))
    else:
        is_correct = norm_student == norm_correct

    score = float(max_score) if is_correct else 0.0
    return score, is_correct


def keyword_extract(text: str) -> list[str]:
    """Extract keywords from text using simple Chinese/English segmentation.

    Uses a lightweight approach: split on punctuation and common stop words.
    For production, consider jieba or other NLP tools.

    Args:
        text: Input text.

    Returns:
        List of keyword strings.
    """
    # Split on punctuation and whitespace
    tokens = re.split(r"[，。、；：！？,.;:!?\s]+", text)
    # Filter empty and very short tokens
    keywords = [t.strip() for t in tokens if len(t.strip()) >= 2]
    # Deduplicate while preserving order
    seen: set[str] = set()
    result: list[str] = []
    for kw in keywords:
        if kw not in seen:
            seen.add(kw)
            result.append(kw)
    return result
