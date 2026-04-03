"""Batch 6 verification script -- source attribution + resource scoring."""
import asyncio
import json
import sys
import os

# Force UTF-8 stdout on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()


async def init_all_databases():
    """Initialize all database connections."""
    from src.db.redis_client import init_redis
    from src.db.mysql import init_mysql
    from src.db.mongodb import init_mongodb
    from src.db.neo4j_client import init_neo4j
    from src.db.chroma import init_chroma

    await init_redis()
    await init_mysql()
    await init_mongodb()
    await init_neo4j()
    init_chroma()
    print("[OK] All databases initialized")


async def close_all_databases():
    """Close all database connections."""
    from src.db.redis_client import close_redis
    from src.db.mysql import close_mysql
    from src.db.mongodb import close_mongodb
    from src.db.neo4j_client import close_neo4j

    for fn in [close_redis, close_mysql, close_mongodb, close_neo4j]:
        try:
            await fn()
        except Exception:
            pass


def seed_test_chunks():
    """Seed a few test chunks into ChromaDB teaching_resources so RAG works."""
    from src.db.chroma import get_collection, TEACHING_RESOURCES

    collection = get_collection(TEACHING_RESOURCES)
    if collection.count() > 0:
        print(f"[OK] teaching_resources already has {collection.count()} chunks, skipping seed")
        return

    print("[INFO] Seeding test chunks into teaching_resources...")
    test_docs = [
        "工程伦理是研究工程实践中道德问题的学科。工程师在设计、建造和维护工程项目时，需要考虑安全性、可靠性和对社会的影响。工程伦理的核心原则包括：保障公众安全与健康、诚实守信、客观公正、尊重知识产权等。",
        "职业道德是指从事某种职业的人在工作中应该遵循的道德规范和行为准则。对于工程师而言，职业道德要求他们在技术决策中优先考虑公众利益，不因个人或商业利益而妥协安全标准。IEEE和NSPE等组织制定了工程师职业道德准则。",
        "挑战者号航天飞机事故是工程伦理领域的经典案例。1986年1月28日，挑战者号在发射后73秒爆炸，七名宇航员全部遇难。事故原因是低温导致O型密封圈失效。工程师罗杰·博伊斯乔利曾警告不要在低温下发射，但管理层忽视了他的建议。",
        "工程师的社会责任包括：确保工程项目的安全性和可靠性；保护环境和自然资源；尊重公众的知情权；在发现安全隐患时及时报告。工程师应当具备举报不安全行为的勇气，即使面临组织压力也不应妥协。",
        "工程伦理决策模型通常包括以下步骤：1）识别伦理问题；2）收集相关信息和事实；3）确定利益相关者；4）考虑可能的行动方案；5）评估各方案的伦理后果；6）做出决策并采取行动；7）反思和评估决策结果。",
    ]
    test_ids = [f"chunk_test_{i:03d}" for i in range(len(test_docs))]
    test_metas = [
        {"course_id": "CRS001", "source": "textbook", "chapter": "CH01"}
        for _ in test_docs
    ]

    collection.add(
        ids=test_ids,
        documents=test_docs,
        metadatas=test_metas,
    )
    print(f"[OK] Seeded {len(test_docs)} test chunks (count now: {collection.count()})")


async def verify_1_teaching_source_attribution():
    """Verify teaching_design_node produces source_references with chunk_id + verified."""
    print("\n" + "=" * 60)
    print("[V1] Teaching Plan Source Attribution (fallback RAG)")
    print("=" * 60)

    from src.agents.teaching_design import teaching_design_node

    state = {
        "user_message": "请为我设计一节关于工程伦理基本概念的教案",
        "teacher_id": "",
        "course_id": "CRS001",
        "session_id": "test-session",
        "teacher_profile": {
            "name": "测试教师",
            "teaching_style": "讲授式",
            "experience_years": 5,
            "expertise_areas": ["工程伦理"],
        },
        "memory_context": "暂无历史参考",
        # NOTE: no lecture_title -> triggers fallback RAG path
    }

    result = await teaching_design_node(state)
    plan = result.get("teaching_plan", {})

    refs = plan.get("source_references", [])
    print(f"  teaching_plan keys: {list(plan.keys())[:12]}")
    print(f"  source_references count: {len(refs)}")

    if refs:
        for r in refs[:3]:
            print(f"    - chunk_id={r.get('chunk_id')}, verified={r.get('verified')}, excerpt={str(r.get('text_excerpt',''))[:30]}")
    else:
        print("  [WARN] source_references is empty (LLM may not have followed instruction)")

    has_refs = len(refs) > 0
    all_have_chunk_id = all(isinstance(r, dict) and "chunk_id" in r for r in refs) if refs else False
    any_verified = any(r.get("verified") is not None for r in refs) if refs else False

    print(f"\n  Assert: has_refs={has_refs}, all_have_chunk_id={all_have_chunk_id}, any_verified={any_verified}")
    passed = has_refs and all_have_chunk_id and any_verified
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
    return passed


async def verify_2_question_source_attribution():
    """Verify question sub-graph produces questions with source_chunk_ids."""
    print("\n" + "=" * 60)
    print("[V2] Question Source Attribution (question sub-graph)")
    print("=" * 60)

    from src.agents.question import build_question_graph

    graph = build_question_graph().compile()

    state = {
        "user_message": "请根据工程伦理基本概念出题",
        "course_id": "CRS001",
        "session_id": "test-session",
        "teacher_id": "",
        "teaching_plan": {
            "topic": "工程伦理基本概念",
            "chapter": "CH01",
            "knowledge_points": ["TP_3464cec9"],
            "objectives": [
                {"description": "理解工程伦理的基本概念", "bloom_level": "understand"}
            ],
        },
        "lecture_title": "工程伦理导论",
        "teacher_topics": ["工程伦理", "职业道德"],
        "matched_topic_ids": ["TP_3464cec9"],
        "knowledge_details": [],
        "knowledge_points": [],
        "question_types": None,
        "difficulty_dist": None,
        "cognitive_dist": None,
        "knowledge_coverage": "all",
        "weak_points": [],
        "use_bank": False,
        "outline": [],
        "source_chunks": {},
        "bank_questions": [],
        "questions": [],
        "validation_summary": None,
        "question_reflection": None,
        "agent_outputs": [],
        "errors": [],
    }

    result = await graph.ainvoke(state)
    qset = result.get("question_set", {})
    questions = qset.get("questions", [])

    print(f"  question_set keys: {list(qset.keys())[:8]}")
    print(f"  questions count: {len(questions)}")

    has_source = 0
    for q in questions[:5]:
        src = q.get("source_chunk_ids", [])
        print(f"    - {q.get('question_id')}: type={q.get('type')}, source_chunk_ids={src[:3]}")
        if src:
            has_source += 1

    total = len(questions)
    all_src = sum(1 for q in questions if q.get("source_chunk_ids"))
    print(f"\n  questions with source_chunk_ids: {all_src}/{total}")

    all_have_field = all("source_chunk_ids" in q for q in questions)
    some_nonempty = has_source > 0

    print(f"  Assert: all_have_field={all_have_field}, some_nonempty={some_nonempty}")
    passed = all_have_field and some_nonempty
    print(f"  Result: {'PASS' if passed else 'PARTIAL'}")
    return passed


async def verify_3_resource_relevance_scoring():
    """Verify _score_resource_relevance filters irrelevant resources."""
    print("\n" + "=" * 60)
    print("[V3] Resource Relevance Scoring (_score_resource_relevance)")
    print("=" * 60)

    from src.agents.resource import _score_resource_relevance

    resources = [
        {"title": "工程伦理导论", "description": "本文介绍了工程伦理的基本概念、发展历史和核心原则，包括诚信、安全和社会责任等内容。"},
        {"title": "职业道德案例分析", "description": "通过挑战者号事故等经典案例分析工程师的职业道德困境和决策过程。"},
        {"title": "Python 机器学习入门", "description": "介绍使用 scikit-learn 进行数据预处理、模型训练和评估的基本流程。"},
        {"title": "家常红烧肉做法", "description": "详细介绍如何制作美味的红烧肉，包括选材、调料和烹饪步骤。"},
    ]

    result = await _score_resource_relevance(
        query="工程伦理基本概念和职业道德",
        resources=resources,
        threshold=0.5,
    )

    print(f"  Input resources: {len(resources)}")
    print(f"  After filtering: {len(result)}")
    for r in result:
        print(f"    - {r['title']}: score={r.get('relevance_score')}, reason={r.get('relevance_explanation', '')[:50]}")

    kept_titles = {r["title"] for r in result}
    irrelevant_filtered = "家常红烧肉做法" not in kept_titles
    relevant_kept = "工程伦理导论" in kept_titles
    all_have_score = all("relevance_score" in r for r in result)
    all_have_explanation = all("relevance_explanation" in r for r in result)

    print(f"\n  Assert: irrelevant_filtered={irrelevant_filtered}, relevant_kept={relevant_kept}")
    print(f"          all_have_score={all_have_score}, all_have_explanation={all_have_explanation}")

    passed = irrelevant_filtered and relevant_kept and all_have_score and all_have_explanation
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
    return passed


async def main():
    await init_all_databases()
    seed_test_chunks()

    results = {}

    for name, fn in [
        ("V1_teaching_source_attr", verify_1_teaching_source_attribution),
        ("V2_question_source_attr", verify_2_question_source_attribution),
        ("V3_resource_scoring", verify_3_resource_relevance_scoring),
    ]:
        try:
            results[name] = await fn()
        except Exception as e:
            print(f"  EXCEPTION in {name}: {e}")
            import traceback; traceback.print_exc()
            results[name] = False

    await close_all_databases()

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for k, v in results.items():
        print(f"  {k}: {'PASS' if v else 'FAIL'}")

    all_pass = all(results.values())
    print(f"\n  Overall: {'ALL PASS' if all_pass else 'SOME FAILED'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
