"""Verify dialogue compression (Batch 5.C)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Clear proxy env vars
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_key, None)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.logger import setup_logging  # noqa: E402

TEACHER_ID = "test_teacher_compress"
SESSION_ID = "test_session_compress"


def make_messages(n: int) -> list[dict[str, str]]:
    """Generate n alternating user/assistant messages."""
    msgs = []
    for i in range(n):
        role = "user" if i % 2 == 0 else "assistant"
        if role == "user":
            msgs.append({"role": role, "content": f"教师问题{i//2+1}: 工程伦理第{i//2+1}讲的教学重点是什么？"})
        else:
            msgs.append({"role": role, "content": f"AI回答{i//2+1}: 第{i//2+1}讲重点包括职业道德规范、工程责任、案例分析等内容。"})
    return msgs


async def main() -> None:
    setup_logging()

    # Init services
    from src.db.redis_client import init_redis, close_redis
    await init_redis()
    print("[OK] Redis initialised")

    # Init MongoDB + ChromaDB for save_dialogue_summary
    mongo_ok = False
    try:
        from src.db.mongodb import init_mongodb, close_mongodb
        await init_mongodb()
        mongo_ok = True
        print("[OK] MongoDB initialised")
    except Exception as e:
        print(f"[WARN] MongoDB unavailable: {e}")

    from src.db.chroma import init_chroma
    init_chroma()
    print("[OK] ChromaDB initialised")

    from src.services.memory_service import (
        compress_dialogue_if_needed,
        load_dialogue_messages,
        save_dialogue_messages,
    )
    from src.db.redis_client import redis_delete

    # Step 1: Write 20 messages
    messages = make_messages(20)
    await save_dialogue_messages(TEACHER_ID, SESSION_ID, messages)
    print(f"\n[1] Saved {len(messages)} messages to Redis")

    # Verify write
    loaded = await load_dialogue_messages(TEACHER_ID, SESSION_ID)
    print(f"[2] Loaded back {len(loaded)} messages")
    assert len(loaded) == 20, f"Expected 20, got {len(loaded)}"

    # Step 2: Compress
    print("[3] Running compress_dialogue_if_needed...")
    compressed = await compress_dialogue_if_needed(TEACHER_ID, SESSION_ID)
    print(f"    Compression performed: {compressed}")

    # Step 3: Load compressed messages
    result = await load_dialogue_messages(TEACHER_ID, SESSION_ID)
    print(f"[4] After compression: {len(result)} messages")

    # Assertions
    expected_count = 1 + 5  # 1 summary + KEEP_RECENT=5
    assert len(result) == expected_count, f"Expected {expected_count}, got {len(result)}"
    assert result[0]["role"] == "system", f"First message role should be 'system', got '{result[0]['role']}'"
    assert result[0]["content"].startswith("[历史对话摘要]"), \
        f"Summary should start with '[历史对话摘要]', got: '{result[0]['content'][:50]}'"

    print(f"\n{'=' * 60}")
    print("Compression Verification — PASSED")
    print(f"{'=' * 60}")
    print(f"  Before: {len(messages)} messages")
    print(f"  After:  {len(result)} messages (1 summary + 5 recent)")
    print(f"  Summary preview: {result[0]['content'][:100]}...")
    print(f"{'=' * 60}")

    # Cleanup
    key = f"dialogue:{TEACHER_ID}:{SESSION_ID}"
    await redis_delete(key)
    print("\n[Cleanup] Deleted test Redis key")

    if mongo_ok:
        await close_mongodb()
    await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
