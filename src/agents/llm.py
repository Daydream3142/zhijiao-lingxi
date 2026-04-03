"""Shared LLM factory for all agents."""

from __future__ import annotations

from typing import Any

from langchain_openai import ChatOpenAI

from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Timeout / retry defaults ─────────────────────────────────
# timeout: total request timeout (seconds), covering connect + read
# max_retries: automatic retries on transient errors (429, 500, 503)
_DEFAULT_TIMEOUT = 60
_DEFAULT_MAX_RETRIES = 2

# ── Task-type presets ────────────────────────────────────────
# Each preset maps to a default temperature suitable for the task.
_TASK_PRESETS: dict[str, dict[str, Any]] = {
    "intent":      {"temperature": 0.1},
    "generation":  {"temperature": 0.7},
    "reflection":  {"temperature": 0.3},
    "rewrite":     {"temperature": 0.3},
    "grading":     {"temperature": 0.2},
    "default":     {"temperature": 0.7},
}


def get_llm(
    *,
    temperature: float | None = None,
    timeout: int = _DEFAULT_TIMEOUT,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    task_type: str = "default",
) -> ChatOpenAI:
    """Create a ChatOpenAI instance from global settings.

    Args:
        temperature: Sampling temperature. None = use task_type preset.
        timeout: Request timeout in seconds.
        max_retries: Automatic retries on transient errors.
        task_type: Preset name (intent/generation/reflection/rewrite/grading/default).

    Returns:
        Configured ChatOpenAI instance.
    """
    settings = get_settings()

    if temperature is None:
        preset = _TASK_PRESETS.get(task_type, _TASK_PRESETS["default"])
        temperature = preset["temperature"]

    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
    )


def get_resource_llm(
    *,
    temperature: float = 0.3,
    timeout: int = _DEFAULT_TIMEOUT,
    max_retries: int = _DEFAULT_MAX_RETRIES,
) -> ChatOpenAI:
    """Create a ChatOpenAI for the Resource Agent.

    Uses dedicated RESOURCE_LLM_* settings if configured,
    otherwise falls back to the main LLM settings (DeepSeek).
    """
    settings = get_settings()
    model = settings.resource_llm_model or settings.llm_model
    api_key = settings.resource_llm_api_key or settings.llm_api_key
    base_url = settings.resource_llm_base_url or settings.llm_base_url

    # SiliconFlow 的 Qwen 系列需要关闭 thinking mode
    kwargs: dict[str, Any] = {}
    if "siliconflow" in (base_url or ""):
        kwargs["model_kwargs"] = {"extra_body": {"enable_thinking": False}}

    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
        **kwargs,
    )


def _get_fallback_llm(
    *,
    temperature: float = 0.7,
    timeout: int = _DEFAULT_TIMEOUT,
    max_retries: int = _DEFAULT_MAX_RETRIES,
) -> ChatOpenAI | None:
    """Create a fallback ChatOpenAI instance, or None if not configured.

    Returns:
        Configured ChatOpenAI instance for fallback, or None.
    """
    settings = get_settings()
    if not settings.llm_fallback_model or not settings.llm_fallback_api_key:
        return None

    return ChatOpenAI(
        model=settings.llm_fallback_model,
        api_key=settings.llm_fallback_api_key,
        base_url=settings.llm_fallback_base_url or settings.llm_base_url,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
    )


async def invoke_with_fallback(
    messages: list[Any],
    *,
    temperature: float | None = None,
    timeout: int = _DEFAULT_TIMEOUT,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    task_type: str = "default",
) -> Any:
    """Invoke LLM with automatic fallback to backup model on failure.

    Args:
        messages: Messages to send (HumanMessage / SystemMessage list or prompt value).
        temperature: Sampling temperature. None = use task_type preset.
        timeout: Request timeout in seconds.
        max_retries: Automatic retries on transient errors.
        task_type: Preset name for default temperature.

    Returns:
        LLM response (AIMessage).

    Raises:
        Exception: If both primary and fallback models fail.
    """
    if temperature is None:
        preset = _TASK_PRESETS.get(task_type, _TASK_PRESETS["default"])
        temperature = preset["temperature"]

    llm = get_llm(temperature=temperature, timeout=timeout, max_retries=max_retries)
    try:
        return await llm.ainvoke(messages)
    except Exception as primary_err:
        logger.warning("Primary LLM failed: %s. Trying fallback...", primary_err)
        fallback = _get_fallback_llm(
            temperature=temperature, timeout=timeout, max_retries=max_retries,
        )
        if fallback is None:
            logger.error("No fallback LLM configured, re-raising primary error")
            raise
        try:
            return await fallback.ainvoke(messages)
        except Exception as fallback_err:
            logger.error("Fallback LLM also failed: %s", fallback_err)
            raise primary_err from fallback_err
