"""Populate simulated student learning data for 20 students in course CRS001.

Generates:
- MySQL: 60 test records (3 per student)
- MySQL: 40 assignment records (2 per student)
- MySQL: ~80 student learning records (3-5 per student)
- MongoDB: ~130 learning behavior logs (5-8 per student)
"""

import asyncio
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.mongodb import (  # noqa: E402
    MongoRepository,
    close_mongodb,
    init_mongodb,
)
from src.db.mysql import (  # noqa: E402
    Assignment,
    StudentLearningRecord,
    Test,
    async_session_factory,
    close_mysql,
    init_mysql,
)

# ── Constants ────────────────────────────────────────────────────

random.seed(42)

COURSE_ID = "CRS001"
STUDENT_IDS = [f"USR_S{str(i).zfill(3)}" for i in range(1, 21)]

# Student tiers for realistic score distribution
TOP_STUDENTS = STUDENT_IDS[:5]       # USR_S001 - USR_S005
MIDDLE_STUDENTS = STUDENT_IDS[5:15]  # USR_S006 - USR_S015
STRUGGLING_STUDENTS = STUDENT_IDS[15:]  # USR_S016 - USR_S020

# Knowledge points grouped by chapter
CHAPTER_TOPICS: dict[str, list[str]] = {
    "CH01": ["TP001", "TP002", "TP003"],
    "CH02": ["TP004", "TP005", "TP006", "TP007"],
    "CH03": ["TP008", "TP009", "TP010"],
    "CH04": ["TP011", "TP012", "TP013", "TP014"],
    "CH05": ["TP015", "TP016", "TP017", "TP018"],
    "CH06": ["TP019", "TP020", "TP021", "TP022"],
    "CH07": ["TP023", "TP024", "TP025"],
    "CH08": ["TP026", "TP027", "TP028"],
    "CH09": ["TP029", "TP030", "TP031", "TP032"],
}

# Topic titles for study_content descriptions
TOPIC_TITLES: dict[str, str] = {
    "TP001": "工程的定义与特征",
    "TP002": "工程师的角色与责任",
    "TP003": "工程师职业发展路径",
    "TP004": "伦理学基本概念",
    "TP005": "工程伦理原则",
    "TP006": "工程伦理案例分析",
    "TP007": "伦理决策框架",
    "TP008": "职业道德基本准则",
    "TP009": "工程师行为规范",
    "TP010": "利益冲突与处理",
    "TP011": "工程安全基本概念",
    "TP012": "风险识别与评估",
    "TP013": "安全事故案例分析",
    "TP014": "应急管理与预案",
    "TP015": "团队建设理论",
    "TP016": "有效沟通技巧",
    "TP017": "冲突管理",
    "TP018": "跨文化沟通",
    "TP019": "项目管理概述",
    "TP020": "项目计划与进度管理",
    "TP021": "质量管理",
    "TP022": "敏捷开发方法",
    "TP023": "创新思维概述",
    "TP024": "设计思维方法",
    "TP025": "TRIZ 创新方法",
    "TP026": "知识产权基础",
    "TP027": "软件知识产权",
    "TP028": "工程相关法律法规",
    "TP029": "可持续发展理念",
    "TP030": "工程的社会影响",
    "TP031": "绿色工程实践",
    "TP032": "企业社会责任",
}

CHAPTER_TITLES: dict[str, str] = {
    "CH01": "工程与工程师",
    "CH02": "工程伦理基础",
    "CH03": "职业道德与行为规范",
    "CH04": "工程安全与风险管理",
    "CH05": "团队协作与沟通",
    "CH06": "项目管理基础",
    "CH07": "创新思维与方法",
    "CH08": "知识产权与法律",
    "CH09": "可持续发展与社会责任",
}

# Resource IDs for behavior logs
RESOURCE_IDS = [f"RES{str(i).zfill(3)}" for i in range(1, 26)]

# Base time reference: 2 months ago from a fixed point for reproducibility
BASE_NOW = datetime(2026, 3, 9, 12, 0, 0, tzinfo=timezone.utc)
TWO_MONTHS_AGO = BASE_NOW - timedelta(days=60)

BEHAVIOR_ACTIONS = [
    "view_resource",
    "watch_video",
    "submit_assignment",
    "take_test",
    "review_notes",
]


# ── Helpers ──────────────────────────────────────────────────────


def _short_uuid() -> str:
    """Generate a 16-char hex ID from uuid4."""
    return uuid.uuid4().hex[:16]


def _random_timestamp(days_ago_start: int = 60, days_ago_end: int = 1) -> datetime:
    """Generate a random datetime between days_ago_start and days_ago_end before BASE_NOW."""
    delta = random.randint(days_ago_end, days_ago_start)
    offset_seconds = random.randint(0, 86400)
    return BASE_NOW - timedelta(days=delta, seconds=offset_seconds)


def _score_for_student(student_id: str, low: int, high: int) -> int:
    """Generate a score within a tier-appropriate range."""
    if student_id in TOP_STUDENTS:
        return random.randint(max(low, 80), min(high, 95))
    elif student_id in MIDDLE_STUDENTS:
        return random.randint(max(low, 60), min(high, 80))
    else:  # struggling
        return random.randint(max(low, 40), min(high, 65))


def _knowledge_points_for_student(student_id: str) -> list[str]:
    """Return a list of knowledge_point_ids appropriate for the student tier."""
    if student_id in TOP_STUDENTS:
        # Cover CH01-CH08 topics
        chapters = ["CH01", "CH02", "CH03", "CH04", "CH05", "CH06", "CH07", "CH08"]
    elif student_id in MIDDLE_STUDENTS:
        # Cover CH01-CH06 topics
        chapters = ["CH01", "CH02", "CH03", "CH04", "CH05", "CH06"]
    else:
        # Struggling: only CH01-CH04
        chapters = ["CH01", "CH02", "CH03", "CH04"]

    all_topics = []
    for ch in chapters:
        all_topics.extend(CHAPTER_TOPICS[ch])
    return all_topics


def _learning_situation_for_student(student_id: str) -> str:
    """Return a learning situation description based on student tier."""
    if student_id in TOP_STUDENTS:
        return random.choice(["掌握良好", "掌握良好", "基本理解"])
    elif student_id in MIDDLE_STUDENTS:
        return random.choice(["基本理解", "掌握良好", "需要加强"])
    else:
        return random.choice(["需要加强", "需要加强", "基本理解"])


# ── Seed Functions ───────────────────────────────────────────────


async def seed_tests() -> None:
    """Insert 60 test records (3 per student) into MySQL."""
    print("  Seeding tests...")
    records: list[Test] = []
    for sid in STUDENT_IDS:
        for i in range(3):
            ts = _random_timestamp(days_ago_start=55 - i * 15, days_ago_end=max(1, 40 - i * 15))
            records.append(
                Test(
                    test_id=_short_uuid(),
                    student_id=sid,
                    course_id=COURSE_ID,
                    timestamp=ts,
                    is_valid=True,
                    score=_score_for_student(sid, 40, 100),
                    question_set_id=None,
                )
            )

    async with async_session_factory() as session:
        async with session.begin():
            for r in records:
                session.add(r)
    print(f"    Tests inserted: {len(records)}")


async def seed_assignments() -> None:
    """Insert 40 assignment records (2 per student) into MySQL."""
    print("  Seeding assignments...")
    records: list[Assignment] = []
    chapter_labels = ["第1章", "第2章", "第3章", "第4章", "第5章"]

    for sid in STUDENT_IDS:
        for i in range(2):
            chapter = chapter_labels[i]
            deadline = BASE_NOW - timedelta(days=40 - i * 20)
            # Submitted 1-5 days before deadline
            submitted = deadline - timedelta(
                days=random.randint(1, 5),
                hours=random.randint(0, 12),
            )
            records.append(
                Assignment(
                    assignment_id=_short_uuid(),
                    course_id=COURSE_ID,
                    student_id=sid,
                    content=f"{chapter}课后作业",
                    deadline=deadline,
                    submitted_at=submitted,
                    score=_score_for_student(sid, 40, 100),
                    grading_detail=None,
                    status="graded",
                )
            )

    async with async_session_factory() as session:
        async with session.begin():
            for r in records:
                session.add(r)
    print(f"    Assignments inserted: {len(records)}")


async def seed_learning_records() -> None:
    """Insert 3-5 student learning records per student into MySQL."""
    print("  Seeding student learning records...")
    records: list[StudentLearningRecord] = []

    for sid in STUDENT_IDS:
        available_topics = _knowledge_points_for_student(sid)
        # Top: 5 records, Middle: 4, Struggling: 3
        if sid in TOP_STUDENTS:
            num_records = 5
        elif sid in MIDDLE_STUDENTS:
            num_records = 4
        else:
            num_records = 3

        chosen_topics = random.sample(
            available_topics, min(num_records, len(available_topics))
        )

        for tp_id in chosen_topics:
            ts = _random_timestamp(days_ago_start=50, days_ago_end=5)
            title = TOPIC_TITLES[tp_id]
            situation = _learning_situation_for_student(sid)
            records.append(
                StudentLearningRecord(
                    record_id=_short_uuid(),
                    student_id=sid,
                    course_id=COURSE_ID,
                    timestamp=ts,
                    study_content=f"学习了{title}",
                    learning_situation=situation,
                    knowledge_point_id=tp_id,
                )
            )

    async with async_session_factory() as session:
        async with session.begin():
            for r in records:
                session.add(r)
    print(f"    Learning records inserted: {len(records)}")


async def seed_behavior_logs() -> None:
    """Insert 5-8 behavior logs per student into MongoDB."""
    print("  Seeding behavior logs (MongoDB)...")
    repo = MongoRepository("learning_behavior_logs")
    total = 0

    for sid in STUDENT_IDS:
        # Top: 7-8, Middle: 5-7, Struggling: 5-6
        if sid in TOP_STUDENTS:
            num_logs = random.randint(7, 8)
        elif sid in MIDDLE_STUDENTS:
            num_logs = random.randint(5, 7)
        else:
            num_logs = random.randint(5, 6)

        for _ in range(num_logs):
            action = random.choice(BEHAVIOR_ACTIONS)

            # Duration varies by tier
            if sid in TOP_STUDENTS:
                duration = random.randint(20, 90)
            elif sid in MIDDLE_STUDENTS:
                duration = random.randint(10, 60)
            else:
                duration = random.randint(5, 35)

            ts = _random_timestamp(days_ago_start=58, days_ago_end=2)

            doc: dict = {
                "student_id": sid,
                "course_id": COURSE_ID,
                "action": action,
                "duration_minutes": duration,
                "timestamp": ts,
            }

            # Attach resource_id for resource-related actions
            if action in ("view_resource", "watch_video", "review_notes"):
                doc["resource_id"] = random.choice(RESOURCE_IDS)

            await repo.insert_one(doc)
            total += 1

    print(f"    Behavior logs inserted: {total}")


# ── Main ─────────────────────────────────────────────────────────


async def main() -> None:
    """Run all seed tasks."""
    print("=== Seeding Student Learning Data ===")
    await init_mysql()
    await init_mongodb()

    await seed_tests()
    await seed_assignments()
    await seed_learning_records()
    await seed_behavior_logs()

    await close_mysql()
    await close_mongodb()
    print("\n=== Done! ===")


if __name__ == "__main__":
    asyncio.run(main())
