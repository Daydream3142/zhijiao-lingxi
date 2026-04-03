"""LangSmith tracing helpers — build RunnableConfig with custom metadata."""

from __future__ import annotations

from langchain_core.runnables import RunnableConfig


def build_trace_config(
    *,
    teacher_id: str = "",
    session_id: str = "",
    intent: str = "",
    run_name: str = "zhijiao-lingxi",
    extra: dict | None = None,
) -> RunnableConfig:
    """Build a RunnableConfig carrying custom metadata for LangSmith traces.

    Args:
        teacher_id: Current teacher identifier.
        session_id: Current workflow session identifier.
        intent: Classified intent (may be empty at invocation time).
        run_name: Top-level run name shown in LangSmith.
        extra: Additional metadata key-value pairs.

    Returns:
        RunnableConfig with metadata and tags populated.
    """
    metadata: dict = {}
    if teacher_id:
        metadata["teacher_id"] = teacher_id
    if session_id:
        metadata["session_id"] = session_id
    if intent:
        metadata["intent"] = intent
    if extra:
        metadata.update(extra)

    tags: list[str] = ["zhijiao-lingxi"]
    if intent:
        tags.append(f"intent:{intent}")

    return RunnableConfig(
        metadata=metadata,
        tags=tags,
        run_name=run_name,
    )
