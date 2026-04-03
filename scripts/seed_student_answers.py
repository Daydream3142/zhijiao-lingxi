"""Generate student answer data from real exam sets in MongoDB, insert into MySQL."""

import asyncio
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.mongodb import MongoRepository, close_mongodb, init_mongodb  # noqa: E402
from src.db.mysql import (  # noqa: E402
    StudentAnswer,
    User,
    async_session_factory,
    close_mysql,
    init_mysql,
)

# ── Student definitions (two classes) ────────────────────────────────

CLS001_STUDENTS = [
    {"id": "USR_S001", "name": "王浩然", "phone": "13900010001", "tier": "excellent"},
    {"id": "USR_S002", "name": "陈思琪", "phone": "13900010002", "tier": "good"},
    {"id": "USR_S003", "name": "刘子轩", "phone": "13900010003", "tier": "medium"},
    {"id": "USR_S004", "name": "杨雨彤", "phone": "13900010004", "tier": "poor"},
    {"id": "USR_S005", "name": "赵天宇", "phone": "13900010005", "tier": "good_high"},
    {"id": "USR_S006", "name": "孙嘉怡", "phone": "13900010006", "tier": "excellent"},
    {"id": "USR_S007", "name": "周博文", "phone": "13900010007", "tier": "medium"},
    {"id": "USR_S008", "name": "吴欣怡", "phone": "13900010008", "tier": "poor"},
    {"id": "USR_S009", "name": "郑凯文", "phone": "13900010009", "tier": "good"},
    {"id": "USR_S010", "name": "黄诗瑶", "phone": "13900010010", "tier": "good_high"},
]

CLS002_STUDENTS = [
    {"id": "USR_S011", "name": "马晨曦", "phone": "13900010011", "tier": "excellent"},
    {"id": "USR_S012", "name": "林雅琪", "phone": "13900010012", "tier": "good_high"},
    {"id": "USR_S013", "name": "何俊杰", "phone": "13900010013", "tier": "good"},
    {"id": "USR_S014", "name": "罗思远", "phone": "13900010014", "tier": "medium"},
    {"id": "USR_S015", "name": "谢雨萱", "phone": "13900010015", "tier": "poor"},
    {"id": "USR_S016", "name": "韩子墨", "phone": "13900010016", "tier": "excellent"},
    {"id": "USR_S017", "name": "唐嘉琪", "phone": "13900010017", "tier": "good"},
    {"id": "USR_S018", "name": "曹文博", "phone": "13900010018", "tier": "medium"},
    {"id": "USR_S019", "name": "邓雅文", "phone": "13900010019", "tier": "good_high"},
    {"id": "USR_S020", "name": "冯子涵", "phone": "13900010020", "tier": "poor"},
]

ALL_STUDENTS = CLS001_STUDENTS + CLS002_STUDENTS

EXAM_SET_IDS = ["12c605f4e78a400d", "d6f285088690433c"]

# A卷 → CLS001, B卷 → CLS002
EXAM_CLASS_MAP = {
    EXAM_SET_IDS[0]: CLS001_STUDENTS,
    EXAM_SET_IDS[1]: CLS002_STUDENTS,
}

# Correct rate by tier for objective questions
CORRECT_RATES = {
    "excellent": 0.90,
    "good_high": 0.80,
    "good": 0.75,
    "medium": 0.60,
    "poor": 0.40,
}

# Short answer quality by tier
SHORT_ANSWER_SCORES = {
    "excellent": (8, 10),   # score range out of 10
    "good_high": (7, 9),
    "good": (5, 7),
    "medium": (4, 6),
    "poor": (2, 4),
}


def _generate_wrong_choice(correct: str, options: list[dict] | None) -> str:
    """Pick a wrong answer for a choice question."""
    all_labels = ["A", "B", "C", "D"]
    wrong = [l for l in all_labels if l != correct]
    return random.choice(wrong)


def _generate_wrong_fill(correct: str) -> str:
    """Generate a plausible but wrong fill answer."""
    wrong_fills = [
        "不确定", "未知", "其他", "暂无", correct[:1] + "..." if correct else "空",
    ]
    return random.choice(wrong_fills)


SHORT_ANSWER_TEMPLATES = {
    "excellent": [
        "该问题涉及{topic}的核心概念。首先，{point1}。其次，{point2}。最后，在实际工程实践中，{point3}。综上所述，工程师需要在专业实践中始终遵循相关准则，并不断提升自身职业素养。",
        "{topic}是工程师职业素养的重要组成部分。从理论层面看，{point1}；从实践层面看，{point2}。此外，{point3}，这对于培养合格的工程人才至关重要。",
    ],
    "good_high": [
        "{topic}方面，主要包括以下几点：第一，{point1}；第二，{point2}。在工程实践中需要特别注意相关规范要求。",
        "关于{topic}，我认为{point1}。同时，{point2}。工程师应当重视这些方面的素养培养。",
    ],
    "good": [
        "{topic}很重要。{point1}。另外{point2}。",
        "我认为{topic}主要涉及{point1}，同时也包括{point2}。",
    ],
    "medium": [
        "{topic}包括{point1}等方面。",
        "关于{topic}，主要是{point1}。",
    ],
    "poor": [
        "不太清楚，可能跟{topic}有关。",
        "{topic}。",
    ],
}

GENERIC_POINTS = [
    "职业道德规范要求工程师诚实守信",
    "团队协作能力是工程项目成功的关键因素",
    "工程师需要持续学习以适应技术发展",
    "安全意识和质量意识贯穿工程全过程",
    "沟通能力有助于项目各方的有效协调",
    "社会责任感要求工程师考虑公共利益",
    "创新思维推动工程技术的进步与发展",
    "法律法规遵从是工程实践的基本要求",
]


def _generate_short_answer(tier: str, question_text: str) -> str:
    """Generate a short answer based on student tier."""
    templates = SHORT_ANSWER_TEMPLATES.get(tier, SHORT_ANSWER_TEMPLATES["medium"])
    template = random.choice(templates)
    topic = question_text[:20] if question_text else "工程师职业素养"
    points = random.sample(GENERIC_POINTS, min(3, len(GENERIC_POINTS)))
    return template.format(
        topic=topic,
        point1=points[0] if len(points) > 0 else "",
        point2=points[1] if len(points) > 1 else "",
        point3=points[2] if len(points) > 2 else "",
    )


async def load_exam_sets() -> dict:
    """Load exam sets from MongoDB (collection: exams, key: exam_id)."""
    repo = MongoRepository("exams")
    exam_sets = {}
    for exam_id in EXAM_SET_IDS:
        doc = await repo.find_one({"exam_id": exam_id})
        if doc:
            exam_sets[exam_id] = doc
            print(f"  Loaded exam: {exam_id} - {doc.get('title', '?')}")
            questions = doc.get("questions", [])
            print(f"    Questions: {len(questions)}")
            for q in questions:
                qid = q.get("question_id", "?")
                qtype = q.get("type", "?")
                print(f"      {qid}: {qtype} ({q.get('score', 0)} pts)")
        else:
            print(f"  WARNING: Exam {exam_id} not found in MongoDB!")
    return exam_sets


def generate_student_answers(
    exam_set: dict, student: dict, exam_label: str, student_index: int,
) -> dict:
    """Generate answers for one student on one exam set.

    Returns a dict with 'answers' (raw answers map) and 'grading_result'
    in GradingResult.model_dump() format.
    """
    questions = exam_set.get("questions", [])
    tier = student["tier"]
    correct_rate = CORRECT_RATES[tier]
    answers = {}
    results = []
    total_score = 0.0

    for q in questions:
        qid = q.get("question_id", "")
        qtype = q.get("type", "")
        max_score = q.get("score", 0)
        correct_answer = q.get("answer", "")

        if qtype == "choice":
            if random.random() < correct_rate:
                student_answer = correct_answer
                earned = max_score
                is_correct = True
            else:
                student_answer = _generate_wrong_choice(correct_answer, q.get("options"))
                earned = 0
                is_correct = False
            answers[qid] = student_answer
            results.append({
                "question_id": qid,
                "student_answer": student_answer,
                "score": earned,
                "max_score": max_score,
                "is_correct": is_correct,
                "dimension_scores": None,
                "deduction_reasons": [],
                "confidence": 0.95,
                "needs_review": False,
                "grading_method": "rule",
                "student_feedback": f"{'正确' if is_correct else '错误'}，正确答案为{correct_answer}",
            })
            total_score += earned

        elif qtype == "true_false":
            if random.random() < correct_rate:
                student_answer = correct_answer
                earned = max_score
                is_correct = True
            else:
                student_answer = "false" if correct_answer == "true" else "true"
                earned = 0
                is_correct = False
            answers[qid] = student_answer
            results.append({
                "question_id": qid,
                "student_answer": student_answer,
                "score": earned,
                "max_score": max_score,
                "is_correct": is_correct,
                "dimension_scores": None,
                "deduction_reasons": [],
                "confidence": 0.95,
                "needs_review": False,
                "grading_method": "rule",
                "student_feedback": f"{'正确' if is_correct else '错误'}，正确答案为{correct_answer}",
            })
            total_score += earned

        elif qtype == "fill":
            if random.random() < correct_rate:
                student_answer = correct_answer
                earned = max_score
                is_correct = True
            else:
                student_answer = _generate_wrong_fill(correct_answer)
                earned = 0
                is_correct = False
            answers[qid] = student_answer
            results.append({
                "question_id": qid,
                "student_answer": student_answer,
                "score": earned,
                "max_score": max_score,
                "is_correct": is_correct,
                "dimension_scores": None,
                "deduction_reasons": [],
                "confidence": 0.95,
                "needs_review": False,
                "grading_method": "rule",
                "student_feedback": f"{'正确' if is_correct else '错误'}，正确答案为{correct_answer}",
            })
            total_score += earned

        elif qtype == "short_answer":
            question_text = q.get("content", q.get("question", ""))
            sa_text = _generate_short_answer(tier, question_text)
            answers[qid] = sa_text
            low, high = SHORT_ANSWER_SCORES[tier]
            earned = round(random.uniform(low, high) * max_score / 10, 1)
            confidence = round(random.uniform(0.75, 0.95), 2)
            results.append({
                "question_id": qid,
                "student_answer": sa_text[:200],
                "score": earned,
                "max_score": max_score,
                "is_correct": None,
                "dimension_scores": None,
                "deduction_reasons": [],
                "confidence": confidence,
                "needs_review": confidence < 0.80,
                "grading_method": "llm",
                "student_feedback": "AI批改：回答基本覆盖要点" if earned >= max_score * 0.6 else "AI批改：回答不够完整，建议补充相关要点",
            })
            total_score += earned

    total_score = round(total_score, 1)
    total_max = sum(q.get("score", 0) for q in questions)
    accuracy_rate = round(total_score / total_max, 3) if total_max > 0 else 0.0
    confidences = [r["confidence"] for r in results]
    avg_confidence = round(sum(confidences) / len(confidences), 3) if confidences else 0.0

    grading_result = {
        "grading_id": f"GRD_{exam_label}_{student_index:03d}",
        "results": results,
        "total_score": total_score,
        "accuracy_rate": accuracy_rate,
        "avg_confidence": avg_confidence,
    }

    return {
        "answers": answers,
        "total_score": total_score,
        "grading_result": grading_result,
    }


async def ensure_student_users() -> None:
    """Create student user records in MySQL if they don't exist."""
    import bcrypt

    hashed = bcrypt.hashpw(b"student123", bcrypt.gensalt()).decode()

    async with async_session_factory() as session:
        async with session.begin():
            for s in ALL_STUDENTS:
                from sqlalchemy import select
                existing = await session.execute(
                    select(User.user_id).where(User.user_id == s["id"])
                )
                if existing.first():
                    continue
                session.add(User(
                    user_id=s["id"],
                    phone=s["phone"],
                    user_password=hashed,
                    user_type="student",
                    is_active=True,
                ))
    print(f"  Ensured {len(ALL_STUDENTS)} student users exist in MySQL")


async def insert_answers(exam_sets: dict) -> int:
    """Generate and insert student answers, partitioned by class."""
    total_inserted = 0

    async with async_session_factory() as session:
        # First, delete old seeded answers to avoid duplicates
        async with session.begin():
            from sqlalchemy import delete
            all_student_ids = [s["id"] for s in ALL_STUDENTS]
            for exam_id in EXAM_SET_IDS:
                await session.execute(
                    delete(StudentAnswer).where(
                        StudentAnswer.exam_set_id == exam_id,
                        StudentAnswer.student_id.in_(all_student_ids),
                    )
                )
        print("  Cleaned up any existing seeded answers")

        # Insert new answers per class
        for exam_id, students in EXAM_CLASS_MAP.items():
            label = "A" if exam_id == EXAM_SET_IDS[0] else "B"
            exam_set = exam_sets.get(exam_id)
            if not exam_set:
                print(f"  SKIP exam {exam_id}: not found in MongoDB")
                continue

            async with session.begin():
                for i, student in enumerate(students, 1):
                    result = generate_student_answers(exam_set, student, label, i)
                    answer_id = f"ANS_{label}_{i:03d}"

                    sa = StudentAnswer(
                        answer_id=answer_id,
                        exam_set_id=exam_id,
                        student_id=student["id"],
                        student_name=student["name"],
                        answers=json.dumps(result["answers"], ensure_ascii=False),
                        total_score=result["total_score"],
                        grading_detail=json.dumps(result["grading_result"], ensure_ascii=False),
                        graded_by="ai",
                        graded_at=datetime.now(timezone.utc),
                        status="graded",
                    )
                    session.add(sa)
                    total_inserted += 1

            print(f"  Exam {label} ({exam_id}): inserted {len(students)} answers (all graded)")

    return total_inserted


async def main() -> None:
    """Main entry point."""
    print("=== Seed Student Answers ===\n")

    print("[1/4] Initializing databases...")
    await init_mysql()
    await init_mongodb()

    print("[2/4] Loading exam sets from MongoDB...")
    exam_sets = await load_exam_sets()
    if not exam_sets:
        print("ERROR: No exam sets found. Aborting.")
        await close_mongodb()
        await close_mysql()
        return

    print(f"\n[3/4] Ensuring student users exist...")
    await ensure_student_users()

    print(f"\n[4/4] Generating and inserting student answers...")
    count = await insert_answers(exam_sets)

    print(f"\nDone! Inserted {count} student answer records (all graded with GradingResult format).")

    await close_mongodb()
    await close_mysql()


if __name__ == "__main__":
    asyncio.run(main())
