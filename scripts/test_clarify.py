"""Verify intent classification clarify fallback (Batch 5.D)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

# Clear proxy env vars
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_key, None)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.logger import setup_logging  # noqa: E402

TEST_MESSAGES = [
    {"message": "嗯", "expected_behavior": "clarify or chat (ambiguous)"},
    {"message": "看看", "expected_behavior": "clarify or chat (ambiguous)"},
    {"message": "帮我生成工程伦理第三讲的教案", "expected_behavior": "lesson_plan (high confidence)"},
]


async def main() -> None:
    setup_logging()

    # Init Redis (non-fatal if unavailable)
    try:
        from src.db.redis_client import init_redis, close_redis
        await init_redis()
        redis_ok = True
    except Exception as e:
        print(f"[WARN] Redis unavailable: {e}")
        redis_ok = False

    from src.agents.orchestrator import identify_intent

    print("=" * 60)
    print("Intent Classification — Clarify Verification")
    print("=" * 60)

    results = []
    for i, test in enumerate(TEST_MESSAGES):
        msg = test["message"]
        state = {
            "user_message": msg,
            "session_id": f"test_clarify_{i}",
            "teacher_profile": None,
            "agent_outputs": [],
        }

        try:
            result = await identify_intent(state)
            intent = result.get("intent", "?")
            outputs = result.get("agent_outputs", [])
            confidence = outputs[0].get("confidence", -1) if outputs else -1
            params = outputs[0].get("params", {}) if outputs else {}

            results.append({
                "message": msg,
                "intent": intent,
                "confidence": confidence,
                "params": params,
                "expected": test["expected_behavior"],
            })

            print(f"\n[{i+1}] Message: '{msg}'")
            print(f"    Intent:     {intent}")
            print(f"    Confidence: {confidence}")
            print(f"    Params:     {json.dumps(params, ensure_ascii=False)}")
            print(f"    Expected:   {test['expected_behavior']}")

        except Exception as e:
            print(f"\n[{i+1}] Message: '{msg}' — ERROR: {e}")
            results.append({"message": msg, "error": str(e)})

    print(f"\n{'=' * 60}")
    print("Summary:")
    for r in results:
        if "error" in r:
            print(f"  '{r['message']}' → ERROR")
        else:
            print(f"  '{r['message']}' → intent={r['intent']}, confidence={r['confidence']}")
    print("=" * 60)

    # Save results
    out_path = Path("data/eval/reports/clarify_verify.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nResults saved to {out_path}")

    if redis_ok:
        await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
