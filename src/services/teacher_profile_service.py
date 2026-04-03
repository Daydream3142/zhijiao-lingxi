"""Teacher profile dynamic preference extraction from refine commands."""

from __future__ import annotations

import re
from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Rule-based preference extraction ──────────────────────────

_TIME_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(\d+)\s*分钟"), "duration_preference"),
    (re.compile(r"时[间长].*?(缩短|延长|增加|减少)"), "duration_direction"),
    (re.compile(r"(缩短|延长|增加|减少).*?时[间长]"), "duration_direction"),
]

_CONTENT_KEYWORDS: dict[str, list[str]] = {
    "add_case": ["加入案例", "添加案例", "增加案例", "补充案例", "加个案例", "多一些案例"],
    "add_interaction": ["加入互动", "增加互动", "添加互动", "多一些互动", "互动环节"],
    "add_discussion": ["加入讨论", "增加讨论", "添加讨论", "小组讨论"],
    "reduce_theory": ["减少理论", "少一些理论", "理论太多"],
    "add_practice": ["加入实践", "增加实践", "动手", "实操", "练习"],
    "simplify": ["简化", "精简", "缩减", "删减"],
}


def extract_preferences_by_rules(refine_commands: list[str]) -> dict[str, Any]:
    """Extract teaching preferences from refine commands using keyword rules.

    Args:
        refine_commands: List of refine instruction strings.

    Returns:
        Dict of extracted preference signals (may be empty).
    """
    preferences: dict[str, Any] = {}
    content_tags: list[str] = []

    for cmd in refine_commands:
        # Time-related preferences
        for pattern, key in _TIME_PATTERNS:
            match = pattern.search(cmd)
            if match:
                preferences[key] = match.group(0)

        # Content preferences
        for tag, keywords in _CONTENT_KEYWORDS.items():
            if any(kw in cmd for kw in keywords):
                if tag not in content_tags:
                    content_tags.append(tag)

    if content_tags:
        preferences["content_preferences"] = content_tags

    return preferences


# ── LLM-based preference extraction ──────────────────────────

_EXTRACT_PROMPT = """你是一个教学偏好分析助手。根据教师在精调教案时发出的指令，提炼出教师的教学风格偏好。

教师精调指令列表：
{commands}

请从以下维度分析并输出 JSON（只输出有明确信号的维度，无信号的不要输出）：
- teaching_style: 教学风格倾向（如"案例驱动"、"互动式"、"理论扎实"等）
- time_preference: 时间分配偏好（如"偏好紧凑节奏"、"给学生充足讨论时间"等）
- content_emphasis: 内容侧重（如"重视实践环节"、"强调案例分析"等）
- interaction_style: 互动偏好（如"偏好小组讨论"、"喜欢提问互动"等）

只输出 JSON，不要其他文字。"""


async def update_teacher_profile_from_dialogue(
    teacher_id: str,
    refine_commands: list[str],
    llm: Any = None,
) -> None:
    """Extract preferences from refine commands and update teacher profile.

    Args:
        teacher_id: The teacher's ID.
        refine_commands: List of refine instruction strings.
        llm: Optional LLM instance for deeper extraction.
    """
    if len(refine_commands) < 2:
        return

    from src.services.memory_service import update_teacher_profile

    # Step 1: rule-based extraction
    rule_prefs = extract_preferences_by_rules(refine_commands)

    # Step 2: LLM extraction (if rules found nothing and LLM available)
    llm_prefs: dict[str, Any] = {}
    if not rule_prefs and llm is not None:
        try:
            import json

            prompt = _EXTRACT_PROMPT.format(
                commands="\n".join(f"- {cmd}" for cmd in refine_commands),
            )
            response = await llm.ainvoke(prompt)
            content = response.content if hasattr(response, "content") else str(response)
            # Extract JSON from response
            content = content.strip()
            if content.startswith("```"):
                content = content.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            llm_prefs = json.loads(content)
        except Exception:
            logger.warning("LLM preference extraction failed", exc_info=True)

    # Merge results
    merged = {**llm_prefs, **rule_prefs}
    if not merged:
        logger.debug("No preferences extracted for teacher %s", teacher_id)
        return

    # Write to MongoDB via memory_service
    await update_teacher_profile(teacher_id, {"preferences": merged})
    logger.info("Updated dynamic preferences for teacher %s: %s", teacher_id, list(merged.keys()))


async def background_update_profile(teacher_id: str, refine_commands: list[str]) -> None:
    """Background task wrapper for update_teacher_profile_from_dialogue.

    Catches all exceptions so asyncio.create_task never surfaces unhandled errors.

    Args:
        teacher_id: The teacher's ID.
        refine_commands: List of refine instruction strings.
    """
    try:
        from src.agents.llm import get_llm

        llm = get_llm(temperature=0.3)
        await update_teacher_profile_from_dialogue(teacher_id, refine_commands, llm=llm)
    except Exception:
        logger.error("Background profile update failed for teacher %s", teacher_id, exc_info=True)
