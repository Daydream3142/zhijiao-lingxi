"""Populate seed data into MySQL, MongoDB, Neo4j."""

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bcrypt  # noqa: E402

from src.db.mongodb import (  # noqa: E402
    close_mongodb,
    get_mongo_db,
    init_mongodb,
)
from src.db.mysql import (  # noqa: E402
    Chapter,
    ClassInfo,
    ClassSchedule,
    ClassStudent,
    Course,
    CourseClass,
    LessonPlan,
    StudentAnswer,
    Subject,
    TeacherExtended,
    TeachingOutline,
    TimeTable,
    User,
    async_session_factory,
    close_mysql,
    init_mysql,
)
from src.config.settings import get_settings  # noqa: E402
from src.db.neo4j_client import (  # noqa: E402
    close_neo4j,
    execute_write,
    init_neo4j,
)

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "seed" / "seed_data.json"


def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def load_seed() -> dict:
    """Load seed data JSON."""
    with open(SEED_FILE, encoding="utf-8") as f:
        return json.load(f)


# ── MySQL ────────────────────────────────────────────────────────


async def seed_mysql(data: dict) -> None:
    """Insert subjects, users (teachers + students), courses, timetable.

    Uses `session.merge()` so the script is idempotent (safe to re-run).
    """
    print("=== Seeding MySQL ===")
    await init_mysql()
    now = datetime.now(timezone.utc)

    async with async_session_factory() as session:
        # Step 1: Subjects + Users (no FK dependencies)
        async with session.begin():
            for s in data["subjects"]:
                await session.merge(Subject(**s))
            for t in data["teachers"]:
                await session.merge(
                    User(
                        user_id=t["user_id"],
                        phone=t.get("phone", t["user_id"]),
                        user_password=hash_password(t["user_password"]),
                        user_type=t["user_type"],
                    )
                )
            for s in data["students"]:
                await session.merge(
                    User(
                        user_id=s["user_id"],
                        phone=s.get("phone", s["user_id"]),
                        user_password=hash_password(s["user_password"]),
                        user_type="student",
                    )
                )
        print(f"  Subjects: {len(data['subjects'])}")
        print(f"  Users: {len(data['teachers']) + len(data['students'])}")

        # Step 2: TeacherExtended (FK -> users)
        async with session.begin():
            for t in data["teachers"]:
                await session.merge(
                    TeacherExtended(
                        teacher_id=t["teacher_id"],
                        user_id=t["user_id"],
                        teacher_name=t["teacher_name"],
                        description=t.get("description"),
                        teaching_style=t.get("teaching_style"),
                        experience_years=t.get("experience_years"),
                        expertise_areas=t.get("expertise_areas"),
                    )
                )
        print(f"  Teachers: {len(data['teachers'])}")

        # Step 3: Courses (FK -> subjects, teacher_extended)
        async with session.begin():
            for c in data["courses"]:
                await session.merge(Course(**c))
        print(f"  Courses: {len(data['courses'])}")

        # Step 4: Timetable (FK -> courses, users)
        async with session.begin():
            course_id = data["courses"][0]["course_id"]
            for s in data["students"]:
                await session.merge(
                    TimeTable(course_id=course_id, student_id=s["user_id"])
                )
        print(f"  Timetable entries: {len(data['students'])}")

        # Step 5: Classes
        async with session.begin():
            await session.merge(ClassInfo(
                class_id="CLS001",
                class_name="计算机2201班",
                teacher_id="TCH001",
                student_count=10,
                semester="2025-Spring",
            ))
            await session.merge(ClassInfo(
                class_id="CLS002",
                class_name="计算机2202班",
                teacher_id="TCH001",
                student_count=10,
                semester="2025-Spring",
            ))
            await session.merge(ClassInfo(
                class_id="CLS003",
                class_name="计算机2203班",
                teacher_id="TCH001",
                student_count=0,
                semester="2025-Spring",
            ))
        print("  Classes: 3")

        # Step 5b: CourseClass associations
        async with session.begin():
            await session.merge(CourseClass(course_id="CRS001", class_id="CLS001"))
            await session.merge(CourseClass(course_id="CRS001", class_id="CLS002"))
        print("  CourseClass associations: 2")

        # Step 6: ClassStudents (split 20 students into 2 classes)
        async with session.begin():
            students = data["students"]
            for i, s in enumerate(students[:10]):
                await session.merge(ClassStudent(
                    class_id="CLS001",
                    student_id=s["user_id"],
                    student_name=s["name"],
                    student_number=f"2022{i+1:04d}",
                ))
            for i, s in enumerate(students[10:20]):
                await session.merge(ClassStudent(
                    class_id="CLS002",
                    student_id=s["user_id"],
                    student_name=s["name"],
                    student_number=f"2022{i+11:04d}",
                ))
        print(f"  ClassStudents: {min(len(students), 20)}")

        # Step 7: Schedules
        from datetime import time as t
        async with session.begin():
            await session.merge(ClassSchedule(
                schedule_id="SCH001",
                course_id="CRS001",
                teacher_id="TCH001",
                weekday=1,
                start_time=t(8, 0),
                end_time=t(9, 40),
                location="教学楼A-301",
                semester="2025-Spring",
                week_start=1,
                week_end=16,
            ))
            await session.merge(ClassSchedule(
                schedule_id="SCH002",
                course_id="CRS001",
                teacher_id="TCH001",
                weekday=3,
                start_time=t(14, 0),
                end_time=t(15, 40),
                location="教学楼A-301",
                semester="2025-Spring",
                week_start=1,
                week_end=16,
            ))
            await session.merge(ClassSchedule(
                schedule_id="SCH003",
                course_id="CRS001",
                teacher_id="TCH001",
                weekday=5,
                start_time=t(10, 0),
                end_time=t(11, 40),
                location="实验楼B-201",
                semester="2025-Spring",
                week_start=1,
                week_end=8,
            ))
        print("  Schedules: 3")

        # Step 8: LessonPlans
        async with session.begin():
            await session.merge(LessonPlan(
                plan_id="LP001",
                course_id="CRS001",
                teacher_id="TCH001",
                content="第一章教案内容：工程师职业素养概述。本章介绍工程师职业的基本素养要求，包括专业能力、职业道德、团队协作等核心内容。",
                version=1,
                status="published",
                published_at=now,
            ))
            await session.merge(LessonPlan(
                plan_id="LP002",
                course_id="CRS001",
                teacher_id="TCH001",
                content="第二章教案内容：工程伦理与职业道德。本章深入探讨工程伦理的基本原则和职业道德规范，结合经典案例分析。",
                version=1,
                status="published",
                published_at=now,
            ))
            await session.merge(LessonPlan(
                plan_id="LP003",
                course_id="CRS001",
                teacher_id="TCH001",
                content="第三章教案内容：工程安全与风险管理（草稿）。",
                version=1,
                status="draft",
            ))
        print("  LessonPlans: 3")

        # Step 9: StudentAnswers
        async with session.begin():
            await session.merge(StudentAnswer(
                answer_id="ANS001",
                exam_set_id="EXAM001",
                student_id="USR_S001",
                student_name="王浩然",
                answers="{}",
                total_score=85.0,
                status="graded",
                graded_by="ai",
                graded_at=now,
            ))
            await session.merge(StudentAnswer(
                answer_id="ANS002",
                exam_set_id="EXAM001",
                student_id="USR_S002",
                student_name="陈思琪",
                answers="{}",
                total_score=72.0,
                status="graded",
                graded_by="ai",
                graded_at=now,
            ))
            await session.merge(StudentAnswer(
                answer_id="ANS003",
                exam_set_id="EXAM001",
                student_id="USR_S003",
                student_name="刘子轩",
                answers="{}",
                status="pending",
            ))
            await session.merge(StudentAnswer(
                answer_id="ANS004",
                exam_set_id="EXAM001",
                student_id="USR_S004",
                student_name="杨雨彤",
                answers="{}",
                status="pending",
            ))
            await session.merge(StudentAnswer(
                answer_id="ANS005",
                exam_set_id="EXAM001",
                student_id="USR_S005",
                student_name="赵天宇",
                answers="{}",
                status="pending",
            ))
        print("  StudentAnswers: 5")

    print("  MySQL seeding complete.")


CHAPTER_TITLES = [
    "CH01 工程师职业素养概述",
    "CH02 工程伦理与职业道德",
    "CH03 工程安全与风险管理",
    "CH04 团队协作与沟通",
    "CH05 项目管理基础",
    "CH06 创新思维与方法",
    "CH07 工程法律法规",
    "CH08 可持续发展与社会责任",
    "CH09 职业发展规划",
]


async def seed_chapters() -> None:
    """Insert chapter rows for CRS001 into MySQL chapters table."""
    print("\n=== Seeding Chapters ===")
    await init_mysql()
    async with async_session_factory() as session:
        async with session.begin():
            for i, title in enumerate(CHAPTER_TITLES, start=1):
                chapter_id = f"CHP{i:03d}"
                await session.merge(Chapter(
                    chapter_id=chapter_id,
                    course_id="CRS001",
                    chapter_name=title,
                    chapter_order=i,
                ))
    print(f"  Chapters: {len(CHAPTER_TITLES)}")
    print("  Chapter seeding complete.")


OUTLINE_DATA = [
    {"lecture_number": 1, "title": "工程师职业素养导论", "topics_text": "工程师定义、职业素养内涵、课程体系", "class_hours": 2},
    {"lecture_number": 2, "title": "工程伦理基础", "topics_text": "伦理学基本概念、工程伦理原则、伦理决策框架", "class_hours": 2},
    {"lecture_number": 3, "title": "职业道德与行为规范", "topics_text": "职业道德规范、行业准则、诚信与责任", "class_hours": 2},
    {"lecture_number": 4, "title": "工程安全与风险管理", "topics_text": "安全意识、风险识别、风险评估方法", "class_hours": 3},
    {"lecture_number": 5, "title": "团队协作与沟通", "topics_text": "团队角色、有效沟通、冲突管理", "class_hours": 2},
    {"lecture_number": 6, "title": "项目管理基础", "topics_text": "项目生命周期、进度管理、质量管理", "class_hours": 3},
    {"lecture_number": 7, "title": "创新思维与方法", "topics_text": "创新思维模式、设计思维、TRIZ方法", "class_hours": 2},
    {"lecture_number": 8, "title": "工程法律法规", "topics_text": "知识产权、合同法、安全生产法", "class_hours": 2},
    {"lecture_number": 9, "title": "可持续发展与社会责任", "topics_text": "可持续工程、环境保护、企业社会责任", "class_hours": 2},
    {"lecture_number": 10, "title": "职业发展规划与总结", "topics_text": "职业路径规划、终身学习、课程总结", "class_hours": 2},
]


async def seed_outlines() -> None:
    """Insert teaching outlines for CRS001 into MySQL."""
    print("\n=== Seeding Teaching Outlines ===")
    await init_mysql()
    async with async_session_factory() as session:
        async with session.begin():
            for i, data in enumerate(OUTLINE_DATA):
                outline_id = f"OTL{i+1:03d}"
                await session.merge(TeachingOutline(
                    outline_id=outline_id,
                    course_id="CRS001",
                    teacher_id="TCH001",
                    lecture_number=data["lecture_number"],
                    title=data["title"],
                    description=f"第{data['lecture_number']}讲：{data['title']}",
                    topics_text=data["topics_text"],
                    class_hours=data["class_hours"],
                    sort_order=data["lecture_number"],
                ))
    print(f"  Teaching Outlines: {len(OUTLINE_DATA)}")
    print("  Outline seeding complete.")


# ── MongoDB ──────────────────────────────────────────────────────


async def seed_mongodb(data: dict) -> None:
    """Insert resource_contents documents.

    Uses update_one(upsert=True) so the script is idempotent (safe to re-run).
    """
    print("\n=== Seeding MongoDB ===")
    await init_mongodb()
    db = get_mongo_db()
    now = datetime.now(timezone.utc)

    # Ensure seed course directories exist
    settings = get_settings()
    for c in data["courses"]:
        settings.ensure_course_directories(c["course_id"])

    # Note: fake resource entries (RES001-RES045) are no longer seeded.
    # Real resources are scanned from zhijiao-resources/ via scan_real_resources().
    print("  Resources: skipped (use scan_real_resources for real files)")

    # Memos
    memos = [
        {
            "memo_id": "MEMO001",
            "teacher_id": "TCH001",
            "title": "准备CH03课件",
            "description": "需要补充最新的职业道德案例",
            "due_date": "2025-04-01",
            "priority": "high",
            "progress": 30,
            "related_course_id": "CRS001",
            "status": "active",
            "created_at": now,
            "updated_at": now,
        },
        {
            "memo_id": "MEMO002",
            "teacher_id": "TCH001",
            "title": "批改上周作业",
            "description": "CH02 课后作业尚未全部批改",
            "due_date": "2025-03-20",
            "priority": "medium",
            "progress": 60,
            "related_course_id": "CRS001",
            "status": "active",
            "created_at": now,
            "updated_at": now,
        },
        {
            "memo_id": "MEMO003",
            "teacher_id": "TCH001",
            "title": "更新课程大纲",
            "description": "根据学院要求更新本学期课程大纲",
            "due_date": "2025-03-25",
            "priority": "low",
            "progress": 0,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        },
        {
            "memo_id": "MEMO004",
            "teacher_id": "TCH001",
            "title": "组织案例讨论",
            "description": "为CH04工程安全章节收集案例素材",
            "due_date": "2025-04-10",
            "priority": "medium",
            "progress": 10,
            "related_course_id": "CRS001",
            "status": "active",
            "created_at": now,
            "updated_at": now,
        },
        {
            "memo_id": "MEMO005",
            "teacher_id": "TCH001",
            "title": "期中考试出题",
            "description": "期中测试覆盖CH01-CH04",
            "due_date": "2025-04-15",
            "priority": "high",
            "progress": 0,
            "related_course_id": "CRS001",
            "status": "active",
            "created_at": now,
            "updated_at": now,
        },
    ]
    for m in memos:
        await db["teacher_memos"].update_one(
            {"memo_id": m["memo_id"]}, {"$set": m}, upsert=True,
        )
    print(f"  Memos: {len(memos)}")

    # Notifications
    notifications = [
        {
            "notification_id": "NTF001",
            "teacher_id": "TCH001",
            "type": "system",
            "title": "系统更新通知",
            "message": "智教灵犀系统已升级到 V3.0，新增批量批改功能。",
            "is_read": False,
            "created_at": now,
        },
        {
            "notification_id": "NTF002",
            "teacher_id": "TCH001",
            "type": "schedule",
            "title": "今日课程提醒",
            "message": "今天 08:00 在教学楼A-301 有工程师职业素养课程。",
            "is_read": False,
            "created_at": now,
            "related_id": "CRS001",
            "related_type": "course",
        },
        {
            "notification_id": "NTF003",
            "teacher_id": "TCH001",
            "type": "agent",
            "title": "教案生成完成",
            "message": "教案「工程伦理基础」已生成，请前往查看。",
            "is_read": True,
            "created_at": now,
            "related_type": "plan",
        },
        {
            "notification_id": "NTF004",
            "teacher_id": "TCH001",
            "type": "agent",
            "title": "试题生成完成",
            "message": "已为 CH02 生成 10 道题目，可前往试卷管理查看。",
            "is_read": True,
            "created_at": now,
            "related_type": "exam",
        },
        {
            "notification_id": "NTF005",
            "teacher_id": "TCH001",
            "type": "system",
            "title": "作业提交提醒",
            "message": "3 名学生提交了 CH02 课后作业。",
            "is_read": False,
            "created_at": now,
        },
        {
            "notification_id": "NTF006",
            "teacher_id": "TCH001",
            "type": "agent",
            "title": "学情分析完成",
            "message": "班级共 20 人，发现 2 个薄弱知识点。",
            "is_read": False,
            "created_at": now,
            "related_type": "analytics",
        },
        {
            "notification_id": "NTF007",
            "teacher_id": "TCH001",
            "type": "schedule",
            "title": "明日课程提醒",
            "message": "明天 14:00 在教学楼A-301 有课。",
            "is_read": False,
            "created_at": now,
        },
        {
            "notification_id": "NTF008",
            "teacher_id": "TCH001",
            "type": "agent",
            "title": "资源推荐",
            "message": "为教案「职业道德与行为规范」推荐了 5 条教学资源。",
            "is_read": True,
            "created_at": now,
            "related_type": "resource",
        },
        {
            "notification_id": "NTF009",
            "teacher_id": "TCH001",
            "type": "system",
            "title": "学期进度提醒",
            "message": "本学期已过半，请检查教学进度。",
            "is_read": False,
            "created_at": now,
        },
        {
            "notification_id": "NTF010",
            "teacher_id": "TCH001",
            "type": "agent",
            "title": "批改完成",
            "message": "已批改 20 份答卷，得分区间 65-92 分。",
            "is_read": False,
            "created_at": now,
            "related_type": "grading",
        },
    ]
    for n in notifications:
        await db["notifications"].update_one(
            {"notification_id": n["notification_id"]}, {"$set": n}, upsert=True,
        )
    print(f"  Notifications: {len(notifications)}")

    # Teaching plans
    teaching_plans = [
        {
            "plan_id": "PLAN001",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "title": "第一章 工程师职业素养概述",
            "status": "published",
            "knowledge_points": ["TP001", "TP002", "TP003"],
            "created_at": now,
            "updated_at": now,
        },
        {
            "plan_id": "PLAN002",
            "teacher_id": "TCH001",
            "course_id": "CRS001",
            "title": "第二章 工程伦理与职业道德",
            "status": "draft",
            "knowledge_points": ["TP004", "TP005", "TP006"],
            "created_at": now,
            "updated_at": now,
        },
    ]
    for tp in teaching_plans:
        await db["teaching_plans"].update_one(
            {"plan_id": tp["plan_id"]}, {"$set": tp}, upsert=True,
        )
    print(f"  Teaching plans: {len(teaching_plans)}")

    # Exams
    exam = {
        "exam_id": "EXAM001",
        "teacher_id": "TCH001",
        "course_id": "CRS001",
        "title": "CH01-CH02 阶段测试",
        "status": "published",
        "questions": [
            {
                "question_id": "Q001",
                "type": "choice",
                "content": "以下哪项不属于工程师的基本职业素养？",
                "options": ["专业能力", "职业道德", "追求利润最大化", "团队协作"],
                "answer": "C",
                "score": 20,
            },
            {
                "question_id": "Q002",
                "type": "choice",
                "content": "工程伦理的核心原则是？",
                "options": ["效率优先", "公众安全与福祉", "经济效益", "技术创新"],
                "answer": "B",
                "score": 20,
            },
            {
                "question_id": "Q003",
                "type": "choice",
                "content": "职业道德规范中，'诚实守信'主要体现在？",
                "options": ["技术报告真实", "不泄露商业秘密", "以上都是", "都不是"],
                "answer": "C",
                "score": 20,
            },
            {
                "question_id": "Q004",
                "type": "short_answer",
                "content": "请简述工程师职业素养的三个核心维度。",
                "answer": "专业能力、职业道德、社会责任",
                "score": 20,
            },
            {
                "question_id": "Q005",
                "type": "short_answer",
                "content": "结合实际案例，分析工程伦理在工程实践中的重要性。",
                "answer": "",
                "score": 20,
            },
        ],
        "total_score": 100,
        "created_at": now,
        "updated_at": now,
    }
    await db["exams"].update_one(
        {"exam_id": exam["exam_id"]}, {"$set": exam}, upsert=True,
    )
    print("  Exams: 1")

    # Operation logs
    from datetime import timedelta
    operation_logs = [
        {
            "log_id": "LOG001",
            "user_id": "USR_T001",
            "operation_type": "create_plan",
            "description": "创建教案「第一章 工程师职业素养概述」",
            "operation_time": now - timedelta(days=5),
            "related_id": "PLAN001",
            "related_type": "teaching_plan",
        },
        {
            "log_id": "LOG002",
            "user_id": "USR_T001",
            "operation_type": "import_students",
            "description": "导入学生名单，共 20 人",
            "operation_time": now - timedelta(days=4),
            "related_type": "class",
        },
        {
            "log_id": "LOG003",
            "user_id": "USR_T001",
            "operation_type": "generate_exam",
            "description": "生成试卷「CH01-CH02 阶段测试」",
            "operation_time": now - timedelta(days=3),
            "related_id": "EXAM001",
            "related_type": "exam",
        },
        {
            "log_id": "LOG004",
            "user_id": "USR_T001",
            "operation_type": "grade_answers",
            "description": "批改作业 2 份，平均分 78.5",
            "operation_time": now - timedelta(days=2),
            "related_id": "EXAM001",
            "related_type": "grading",
        },
        {
            "log_id": "LOG005",
            "user_id": "USR_T001",
            "operation_type": "publish_plan",
            "description": "发布教案「第一章 工程师职业素养概述」",
            "operation_time": now - timedelta(days=1),
            "related_id": "PLAN001",
            "related_type": "teaching_plan",
        },
    ]
    for log in operation_logs:
        await db["operation_logs"].update_one(
            {"log_id": log["log_id"]}, {"$set": log}, upsert=True,
        )
    print(f"  Operation logs: {len(operation_logs)}")

    # Create indexes
    await db["teacher_memos"].create_index([("teacher_id", 1), ("status", 1)])
    await db["teacher_memos"].create_index([("due_date", 1)])
    await db["notifications"].create_index([("teacher_id", 1), ("is_read", 1)])
    await db["notifications"].create_index([("created_at", -1)])
    await db["operation_logs"].create_index([("user_id", 1), ("operation_time", -1)])
    print("  Indexes created for teacher_memos, notifications, operation_logs")

    print("  MongoDB seeding complete.")


# ── Neo4j ────────────────────────────────────────────────────────


async def seed_neo4j(data: dict) -> None:
    """Insert nodes and relationships into the knowledge graph."""
    print("\n=== Seeding Neo4j ===")
    await init_neo4j()

    # Course node
    c = data["courses"][0]
    s = data["subjects"][0]
    await execute_write(
        """
        MERGE (c:Course {course_id: $course_id})
        SET c.course_name = $course_name,
            c.description = $description,
            c.credit = $credit,
            c.semester = $semester
        """,
        {
            "course_id": c["course_id"],
            "course_name": c["course_name"],
            "description": s.get("description", ""),
            "credit": s["credit"],
            "semester": c["semester"],
        },
    )
    print("  Course node: 1")

    # Topic nodes
    for tp in data["knowledge_points"]:
        await execute_write(
            """
            MERGE (t:Topic {topic_id: $topic_id})
            SET t.title = $title,
                t.level = $level,
                t.difficulty = $difficulty,
                t.keywords = $keywords,
                t.core_competency = $core_competency
            """,
            tp,
        )
    print(f"  Topic nodes: {len(data['knowledge_points'])}")

    # Course -[:COVERS]-> Topic
    for tp in data["knowledge_points"]:
        weight = 1.0 if tp["level"] == "核心" else (0.7 if tp["level"] == "进阶" else 0.5)
        await execute_write(
            """
            MATCH (c:Course {course_id: $course_id})
            MATCH (t:Topic {topic_id: $topic_id})
            MERGE (c)-[r:COVERS]->(t)
            SET r.weight = $weight
            """,
            {
                "course_id": c["course_id"],
                "topic_id": tp["topic_id"],
                "weight": weight,
            },
        )
    print(f"  COVERS relations: {len(data['knowledge_points'])}")

    # Resource nodes
    for r in data["resources"]:
        await execute_write(
            """
            MERGE (r:Resource {resource_id: $resource_id})
            SET r.type = $type,
                r.format = $format,
                r.source = $source,
                r.rating = $rating,
                r.usage_count = 0
            """,
            {
                "resource_id": r["resource_id"],
                "type": r["resource_type"],
                "format": r["format"],
                "source": r["source"],
                "rating": r["rating"],
            },
        )
    print(f"  Resource nodes: {len(data['resources'])}")

    # Topic -[:RELATED_RESOURCE]-> Resource
    rel_count = 0
    for r in data["resources"]:
        for kp_id in r["knowledge_points"]:
            await execute_write(
                """
                MATCH (t:Topic {topic_id: $topic_id})
                MATCH (r:Resource {resource_id: $resource_id})
                MERGE (t)-[rel:RELATED_RESOURCE]->(r)
                SET rel.relevance_score = 5,
                    rel.usage_scenario = $scenario
                """,
                {
                    "topic_id": kp_id,
                    "resource_id": r["resource_id"],
                    "scenario": "课堂教学",
                },
            )
            rel_count += 1
    print(f"  RELATED_RESOURCE relations: {rel_count}")

    # PREREQUISITE relations
    for pr in data["prerequisite_relations"]:
        await execute_write(
            """
            MATCH (a:Topic {topic_id: $from})
            MATCH (b:Topic {topic_id: $to})
            MERGE (a)-[r:PREREQUISITE]->(b)
            SET r.dependency_level = $level
            """,
            {"from": pr["from"], "to": pr["to"], "level": pr["dependency_level"]},
        )
    print(f"  PREREQUISITE relations: {len(data['prerequisite_relations'])}")

    # KNOWLEDGE_LINK relations
    for kl in data["knowledge_links"]:
        await execute_write(
            """
            MATCH (a:Topic {topic_id: $from})
            MATCH (b:Topic {topic_id: $to})
            MERGE (a)-[r:KNOWLEDGE_LINK]->(b)
            SET r.relation_type = $type
            """,
            {"from": kl["from"], "to": kl["to"], "type": kl["relation_type"]},
        )
    print(f"  KNOWLEDGE_LINK relations: {len(data['knowledge_links'])}")

    # Competency nodes
    for comp in data["competencies"]:
        await execute_write(
            """
            MERGE (c:Competency {competency_id: $competency_id})
            SET c.name = $name,
                c.level = $level,
                c.description = $description
            """,
            comp,
        )
    print(f"  Competency nodes: {len(data['competencies'])}")

    # Topic -[:DEVELOPS]-> Competency
    for m in data["competency_mappings"]:
        await execute_write(
            """
            MATCH (t:Topic {topic_id: $topic_id})
            MATCH (c:Competency {competency_id: $competency_id})
            MERGE (t)-[r:DEVELOPS]->(c)
            SET r.impact_factor = $impact_factor
            """,
            m,
        )
    print(f"  DEVELOPS relations: {len(data['competency_mappings'])}")

    print("  Neo4j seeding complete.")


# ── Main ─────────────────────────────────────────────────────────


async def scan_real_resources() -> None:
    """Scan zhijiao-resources directories and index real files into MongoDB."""
    print("\n=== Scanning Real Resources ===")
    try:
        from src.services.resource_scanner import ResourceScanner

        scanner = ResourceScanner()
        result = await scanner.scan_and_index(course_id="", since_hours=0)
        print(f"  Scanned: {result['scanned']}, New: {result['new']}, "
              f"Skipped: {result['skipped']}, Failed: {result['failed']}")
    except Exception as e:
        print(f"  Resource scan failed (non-fatal): {e}")
    print("  Real resource scan complete.")


async def main() -> None:
    """Run all seed tasks."""
    data = load_seed()
    print(f"Loaded seed data from {SEED_FILE}\n")

    await seed_mysql(data)
    await seed_chapters()
    await seed_outlines()
    await seed_mongodb(data)
    await seed_neo4j(data)
    await scan_real_resources()

    await close_mysql()
    await close_mongodb()
    await close_neo4j()
    print("\n=== All seed data inserted successfully! ===")


if __name__ == "__main__":
    asyncio.run(main())
