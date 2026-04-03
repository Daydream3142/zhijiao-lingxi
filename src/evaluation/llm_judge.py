"""LLM-based evaluation judge for RAG quality."""

from __future__ import annotations

import json
import re
from typing import Any

from src.agents.llm import get_llm
from src.utils.logger import get_logger

logger = get_logger(__name__)


class LLMJudge:
    """Use LLM to judge RAG generation quality."""

    def __init__(self) -> None:
        self._llm = get_llm(temperature=0.1)

    async def judge_faithfulness(
        self,
        answer: str,
        context: str,
    ) -> dict[str, Any]:
        """Judge whether the answer is faithful to the context.

        Returns:
            Dict with keys: score (1-5), reasoning.
        """
        prompt = (
            "你是一个评估专家。请判断以下回答是否忠实于给定的上下文信息。\n"
            "评分标准（1-5分）：\n"
            "1分：回答完全与上下文无关或包含虚构信息\n"
            "2分：回答部分基于上下文但有明显错误\n"
            "3分：回答基本忠实但有小的偏差\n"
            "4分：回答忠实于上下文，仅有细微不足\n"
            "5分：回答完全忠实于上下文\n\n"
            f"上下文：\n{context}\n\n"
            f"回答：\n{answer}\n\n"
            '请以JSON格式返回：{{"score": <1-5>, "reasoning": "<简要说明>"}}'
        )
        return await self._invoke_and_parse(prompt)

    async def judge_relevancy(
        self,
        answer: str,
        query: str,
    ) -> dict[str, Any]:
        """Judge whether the answer is relevant to the query.

        Returns:
            Dict with keys: score (1-5), reasoning.
        """
        prompt = (
            "你是一个评估专家。请判断以下回答与用户问题的相关性。\n"
            "评分标准（1-5分）：\n"
            "1分：完全不相关\n"
            "2分：略有相关但未回答问题\n"
            "3分：部分回答了问题\n"
            "4分：较好地回答了问题\n"
            "5分：完全且准确地回答了问题\n\n"
            f"问题：\n{query}\n\n"
            f"回答：\n{answer}\n\n"
            '请以JSON格式返回：{{"score": <1-5>, "reasoning": "<简要说明>"}}'
        )
        return await self._invoke_and_parse(prompt)

    async def judge_completeness(
        self,
        answer: str,
        golden_keywords: list[str],
    ) -> dict[str, Any]:
        """Judge whether the answer covers the expected key points.

        Returns:
            Dict with keys: score (1-5), reasoning, covered_keywords.
        """
        kw_str = "、".join(golden_keywords)
        prompt = (
            "你是一个评估专家。请判断以下回答是否覆盖了预期的关键知识点。\n"
            "评分标准（1-5分）：\n"
            "1分：未覆盖任何关键点\n"
            "2分：覆盖了少于25%的关键点\n"
            "3分：覆盖了25-50%的关键点\n"
            "4分：覆盖了50-75%的关键点\n"
            "5分：覆盖了75%以上的关键点\n\n"
            f"预期关键点：{kw_str}\n\n"
            f"回答：\n{answer}\n\n"
            '请以JSON格式返回：{{"score": <1-5>, "reasoning": "<简要说明>", '
            '"covered_keywords": ["<已覆盖的关键词>"]}}'
        )
        return await self._invoke_and_parse(prompt)

    async def _invoke_and_parse(self, prompt: str) -> dict[str, Any]:
        """Invoke LLM and parse JSON response with fallback."""
        try:
            response = await self._llm.ainvoke(prompt)
            text = response.content if hasattr(response, "content") else str(response)

            # Try to extract JSON from response
            json_match = re.search(r"\{[^{}]*\}", text, re.DOTALL)
            if json_match:
                return json.loads(json_match.group())

            return {"score": 0, "reasoning": f"Failed to parse: {text[:200]}"}
        except Exception as e:
            logger.warning("LLM judge invocation failed: %s", e)
            return {"score": 0, "reasoning": f"Error: {e}"}
