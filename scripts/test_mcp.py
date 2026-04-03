"""Smoke test for MCP servers.

Requires FastAPI app to be running: uvicorn src.main:app --port 8000
Connects to all 3 MCP endpoints, discovers tools, and runs a smoke test for each.
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

MCP_ENDPOINTS = {
    "search": "http://localhost:8000/mcp/search/mcp/",
    "knowledge": "http://localhost:8000/mcp/knowledge/mcp/",
    "web": "http://localhost:8000/mcp/web/mcp/",
}

SMOKE_TESTS = {
    "search": ("semantic_search", {"query": "工程伦理案例", "top_k": 3}),
    "knowledge": ("get_course_topics", {"course_id": "C001"}),
    "web": ("web_search_general", {"query": "工程伦理 教学", "max_results": 2}),
}


async def test_server(name: str, url: str) -> bool:
    """Test a single MCP server: discover tools and run a smoke test.

    Args:
        name: Server name for display.
        url: MCP endpoint URL.

    Returns:
        True if all tests pass.
    """
    print(f"\n{'='*60}")
    print(f"  MCP Server: {name} ({url})")
    print(f"{'='*60}")

    try:
        async with streamable_http_client(url) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()

                # Discover tools
                tools_result = await session.list_tools()
                tools = tools_result.tools
                print(f"\n  Discovered {len(tools)} tools:")
                for t in tools:
                    desc = (t.description or "")[:60]
                    print(f"    - {t.name}: {desc}")

                # Smoke test
                tool_name, args = SMOKE_TESTS[name]
                print(f"\n  Smoke test: {tool_name}({json.dumps(args, ensure_ascii=False)})")
                result = await session.call_tool(tool_name, args)
                texts = [c.text for c in result.content if hasattr(c, "text")]
                output = texts[0] if texts else str(result.content)

                # Try to pretty-print JSON
                try:
                    parsed = json.loads(output)
                    count = len(parsed) if isinstance(parsed, list) else 1
                    print(f"  Result: {count} items returned")
                    preview = json.dumps(parsed[:2] if isinstance(parsed, list) else parsed,
                                         ensure_ascii=False, indent=2)
                    if len(preview) > 500:
                        preview = preview[:500] + "..."
                    print(f"  Preview:\n{preview}")
                except (json.JSONDecodeError, TypeError):
                    print(f"  Result: {output[:300]}")

                print(f"\n  [PASS] {name}")
                return True

    except Exception as e:
        print(f"\n  [FAIL] {name}: {e}")
        return False


async def main() -> None:
    """Run all MCP server tests."""
    print("MCP Server Smoke Tests")
    print("Ensure FastAPI is running: uvicorn src.main:app --port 8000\n")

    results: dict[str, bool] = {}
    for name, url in MCP_ENDPOINTS.items():
        results[name] = await test_server(name, url)

    # Summary
    print(f"\n{'='*60}")
    print("  Summary")
    print(f"{'='*60}")
    total_tools = 0
    for name, passed in results.items():
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] {name}")
    passed_count = sum(1 for v in results.values() if v)
    print(f"\n  {passed_count}/{len(results)} servers passed")

    if passed_count < len(results):
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
