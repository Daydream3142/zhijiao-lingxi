"""Unit test for the LangGraph echo workflow (Mock LLM)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.agents.orchestrator import build_echo_graph


@pytest.mark.asyncio
async def test_echo_workflow_returns_llm_reply() -> None:
    """Echo workflow should call LLM and return messages + agent_outputs."""
    mock_response = AsyncMock()
    mock_response.content = "这是一个模拟的LLM回复"

    with patch("src.agents.orchestrator.get_llm") as mock_get_llm:
        mock_instance = AsyncMock()
        mock_instance.ainvoke.return_value = mock_response
        mock_get_llm.return_value = mock_instance

        workflow = build_echo_graph().compile()
        result = await workflow.ainvoke(
            {
                "user_message": "你好",
                "session_id": "test-session",
                "course_id": "CRS001",
                "teacher_id": "",
                "messages": [],
                "agent_outputs": [],
                "errors": [],
                "resources": [],
            }
        )

    # Verify messages
    assert len(result["messages"]) == 2
    assert result["messages"][0]["role"] == "user"
    assert result["messages"][0]["content"] == "你好"
    assert result["messages"][1]["role"] == "assistant"
    assert result["messages"][1]["content"] == "这是一个模拟的LLM回复"

    # Verify agent_outputs
    assert len(result["agent_outputs"]) == 1
    assert result["agent_outputs"][0]["agent"] == "echo"
    assert result["agent_outputs"][0]["output"] == "这是一个模拟的LLM回复"

    # Verify LLM was called with user message
    mock_instance.ainvoke.assert_called_once_with("你好")
