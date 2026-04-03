"""Text utilities for prompt budget management."""

from src.utils.logger import get_logger

logger = get_logger(__name__)


def truncate_with_warning(
    text: str, max_chars: int, label: str,
) -> str:
    """Truncate text to max_chars at paragraph boundary with warning log.

    Args:
        text: Text to truncate.
        max_chars: Maximum character count.
        label: Label for warning log (e.g., "lecture_context").

    Returns:
        Truncated text, or original if within limit.
    """
    if len(text) <= max_chars:
        return text
    # Find last newline before max_chars for clean break
    cut = text[:max_chars].rfind("\n")
    if cut < max_chars // 2:
        cut = max_chars
    truncated = text[:cut]
    logger.warning(
        "Prompt budget: %s truncated from %d to %d chars",
        label, len(text), len(truncated),
    )
    return truncated
