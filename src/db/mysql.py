"""MySQL async engine, session factory, and ORM models."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, Time, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from src.config.settings import get_settings


# ── DeclarativeBase ──────────────────────────────────────────────
class Base(DeclarativeBase):
    """SQLAlchemy declarative base for all ORM models."""


# ── ORM Models ──────────────────────────────────────────────────


class User(Base):
    """User base information table."""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_password: Mapped[str] = mapped_column(String(128))
    user_type: Mapped[str] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now()
    )


class TeacherExtended(Base):
    """Teacher extended information table."""

    __tablename__ = "teacher_extended"

    teacher_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.user_id"))
    teacher_name: Mapped[str] = mapped_column(String(32))
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    teaching_style: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    experience_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expertise_areas: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Subject(Base):
    """Subject information table."""

    __tablename__ = "subjects"

    subject_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    subject_name: Mapped[str] = mapped_column(String(64))
    period: Mapped[int] = mapped_column(Integer)
    credit: Mapped[int] = mapped_column(Integer)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class Course(Base):
    """Course metadata table."""

    __tablename__ = "courses"

    course_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    subject_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("subjects.subject_id")
    )
    course_name: Mapped[str] = mapped_column(String(64))
    teacher_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("teacher_extended.teacher_id")
    )
    allowed_number: Mapped[int] = mapped_column(Integer, default=80)
    enrolled_number: Mapped[int] = mapped_column(Integer, default=0)
    course_info: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    semester: Mapped[str] = mapped_column(String(32))


class Chapter(Base):
    """Chapter information table."""

    __tablename__ = "chapters"

    chapter_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    chapter_name: Mapped[str] = mapped_column(String(128))
    chapter_order: Mapped[int] = mapped_column(Integer, default=0)


class LessonPlan(Base):
    """Lesson plan base information table."""

    __tablename__ = "lesson_plans"

    plan_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    teacher_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("teacher_extended.teacher_id")
    )
    content: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    outline_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    lecture_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now()
    )


class StudentLearningRecord(Base):
    """Student learning record table."""

    __tablename__ = "student_learning_records"

    record_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id")
    )
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    study_content: Mapped[str] = mapped_column(String(255))
    learning_situation: Mapped[str] = mapped_column(String(255))
    knowledge_point_id: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )


class Assignment(Base):
    """Assignment metadata table."""

    __tablename__ = "assignments"

    assignment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id")
    )
    content: Mapped[str] = mapped_column(Text)
    deadline: Mapped[datetime] = mapped_column(DateTime)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    grading_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")


class Test(Base):
    """Test metadata table."""

    __tablename__ = "tests"

    test_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id")
    )
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    question_set_id: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )


class TimeTable(Base):
    """Course enrollment (timetable) table."""

    __tablename__ = "timetable"

    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id"), primary_key=True
    )
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id"), primary_key=True
    )
    enrolled_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class ClassSchedule(Base):
    """Teacher class schedule table."""

    __tablename__ = "class_schedules"

    schedule_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    teacher_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("teacher_extended.teacher_id")
    )
    weekday: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[datetime] = mapped_column(Time)
    end_time: Mapped[datetime] = mapped_column(Time)
    location: Mapped[str] = mapped_column(String(64))
    semester: Mapped[str] = mapped_column(String(32))
    week_start: Mapped[int] = mapped_column(Integer, default=1)
    week_end: Mapped[int] = mapped_column(Integer, default=16)


class ClassInfo(Base):
    """Class information table."""

    __tablename__ = "class_info"

    class_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    class_name: Mapped[str] = mapped_column(String(64))
    teacher_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("teacher_extended.teacher_id")
    )
    student_count: Mapped[int] = mapped_column(Integer, default=0)
    semester: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class ClassStudent(Base):
    """Class-student association table."""

    __tablename__ = "class_students"

    class_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("class_info.class_id"), primary_key=True
    )
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id"), primary_key=True
    )
    student_name: Mapped[str] = mapped_column(String(32))
    student_number: Mapped[str] = mapped_column(String(32))
    enrolled_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class CourseClass(Base):
    """Course-class many-to-many association table."""

    __tablename__ = "course_classes"

    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id"), primary_key=True
    )
    class_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("class_info.class_id"), primary_key=True
    )


class StudentAnswer(Base):
    """Student answer submission table."""

    __tablename__ = "student_answers"

    answer_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    exam_set_id: Mapped[str] = mapped_column(String(32), index=True)
    student_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.user_id")
    )
    student_name: Mapped[str] = mapped_column(String(32))
    answers: Mapped[str] = mapped_column(Text)
    total_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    grading_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    graded_by: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    graded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    teacher_adjustments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


class TeachingOutline(Base):
    """Teaching outline (lecture-based syllabus) table."""

    __tablename__ = "teaching_outlines"

    outline_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    course_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("courses.course_id")
    )
    teacher_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("teacher_extended.teacher_id")
    )
    lecture_number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(128))
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    topics_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    class_hours: Mapped[int] = mapped_column(Integer, default=2)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    matched_topic_ids: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now()
    )


class PlanResource(Base):
    """Lesson plan - resource association table."""

    __tablename__ = "plan_resources"

    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("lesson_plans.plan_id"), primary_key=True
    )
    resource_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


# ── Engine & Session Factory ─────────────────────────────────────

_engine = create_async_engine(
    get_settings().mysql_dsn,
    echo=get_settings().debug,
    pool_size=10,
    max_overflow=20,
    pool_recycle=3600,
)

async_session_factory = async_sessionmaker(
    _engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_async_session() -> AsyncSession:  # type: ignore[misc]
    """Yield an async session (for FastAPI Depends)."""
    async with async_session_factory() as session:
        yield session


async def init_mysql() -> None:
    """Create all tables (used in lifespan / init scripts)."""
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_mysql() -> None:
    """Dispose the engine connection pool."""
    await _engine.dispose()
