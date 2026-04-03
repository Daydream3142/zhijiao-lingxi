"""Course service: course and chapter queries from MySQL + Neo4j."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mysql import Chapter, ClassInfo, Course, CourseClass
from src.models.course import (
    ChapterInfo,
    CourseClassInfo,
    CourseCreate,
    CourseInfo,
    CourseListItem,
    CourseUpdate,
)


async def _get_course_classes(
    session: AsyncSession, course_id: str,
) -> list[CourseClassInfo]:
    """Get classes associated with a course."""
    result = await session.execute(
        select(ClassInfo.class_id, ClassInfo.class_name, ClassInfo.student_count)
        .join(CourseClass, CourseClass.class_id == ClassInfo.class_id)
        .where(CourseClass.course_id == course_id)
    )
    return [
        CourseClassInfo(
            class_id=row.class_id,
            class_name=row.class_name,
            student_count=row.student_count,
        )
        for row in result.all()
    ]


async def create_course(
    session: AsyncSession, teacher_id: str, data: CourseCreate,
) -> str:
    """Create a new course with class associations.

    Args:
        session: SQLAlchemy async session.
        teacher_id: Teacher's ID.
        data: Course creation data.

    Returns:
        The generated course_id.
    """
    # Validate classes exist if provided
    total_students = 0
    if data.class_ids:
        result = await session.execute(
            select(ClassInfo).where(ClassInfo.class_id.in_(data.class_ids))
        )
        found_classes = result.scalars().all()
        found_ids = {c.class_id for c in found_classes}
        missing = set(data.class_ids) - found_ids
        if missing:
            raise ValueError(f"班级不存在: {', '.join(missing)}")
        total_students = sum(c.student_count for c in found_classes)

    course_id = "CRS" + uuid.uuid4().hex[:8].upper()
    course = Course(
        course_id=course_id,
        course_name=data.course_name,
        subject_id=data.subject_id,
        teacher_id=teacher_id,
        semester=data.semester,
        allowed_number=data.allowed_number,
        enrolled_number=total_students,
        course_info=data.course_info,
    )
    session.add(course)
    await session.flush()

    # Create course directory structure
    from src.config.settings import get_settings
    get_settings().ensure_course_directories(course_id)

    # Create associations
    for class_id in data.class_ids:
        session.add(CourseClass(course_id=course_id, class_id=class_id))
    await session.flush()

    return course_id


async def update_course(
    session: AsyncSession, course_id: str, teacher_id: str, data: CourseUpdate,
) -> bool:
    """Update a course's editable fields.

    Args:
        session: SQLAlchemy async session.
        course_id: Course ID.
        teacher_id: Teacher ID for ownership check.
        data: Fields to update.

    Returns:
        True if updated successfully.
    """
    result = await session.execute(
        select(Course).where(
            Course.course_id == course_id,
            Course.teacher_id == teacher_id,
        )
    )
    course = result.scalar_one_or_none()
    if course is None:
        return False

    if data.course_name is not None:
        course.course_name = data.course_name
    if data.course_info is not None:
        course.course_info = data.course_info
    if data.allowed_number is not None:
        course.allowed_number = data.allowed_number

    if data.class_ids is not None:
        # Validate classes
        if data.class_ids:
            cls_result = await session.execute(
                select(ClassInfo).where(ClassInfo.class_id.in_(data.class_ids))
            )
            found_classes = cls_result.scalars().all()
            found_ids = {c.class_id for c in found_classes}
            missing = set(data.class_ids) - found_ids
            if missing:
                raise ValueError(f"班级不存在: {', '.join(missing)}")
            course.enrolled_number = sum(c.student_count for c in found_classes)
        else:
            course.enrolled_number = 0

        # Replace associations
        await session.execute(
            delete(CourseClass).where(CourseClass.course_id == course_id)
        )
        for class_id in data.class_ids:
            session.add(CourseClass(course_id=course_id, class_id=class_id))

    await session.flush()
    return True


async def delete_course(
    session: AsyncSession, course_id: str, teacher_id: str,
) -> bool:
    """Delete a course and its class associations.

    Args:
        session: SQLAlchemy async session.
        course_id: Course ID.
        teacher_id: Teacher ID for ownership check.

    Returns:
        True if deleted.
    """
    result = await session.execute(
        select(Course).where(
            Course.course_id == course_id,
            Course.teacher_id == teacher_id,
        )
    )
    course = result.scalar_one_or_none()
    if course is None:
        return False

    await session.execute(
        delete(CourseClass).where(CourseClass.course_id == course_id)
    )
    await session.delete(course)
    return True


async def get_teacher_courses(
    session: AsyncSession, teacher_id: str,
) -> list[CourseListItem]:
    """List courses belonging to a teacher with class info.

    Args:
        session: SQLAlchemy async session.
        teacher_id: Teacher's ID.

    Returns:
        List of CourseListItem.
    """
    result = await session.execute(
        select(Course).where(Course.teacher_id == teacher_id)
    )
    courses = result.scalars().all()

    items = []
    for c in courses:
        classes = await _get_course_classes(session, c.course_id)
        class_names = ", ".join(cl.class_name for cl in classes)
        total_students = sum(cl.student_count for cl in classes)
        items.append(
            CourseListItem(
                course_id=c.course_id,
                course_name=c.course_name,
                semester=c.semester,
                enrolled_number=c.enrolled_number,
                classes=classes,
                class_names=class_names,
                total_students=total_students,
            )
        )
    return items


async def get_course_detail(
    session: AsyncSession, course_id: str,
) -> CourseInfo | None:
    """Get course detail with chapters and class info.

    Args:
        session: SQLAlchemy async session.
        course_id: Course ID.

    Returns:
        CourseInfo or None if not found.
    """
    result = await session.execute(
        select(Course).where(Course.course_id == course_id)
    )
    course = result.scalar_one_or_none()
    if course is None:
        return None

    classes = await _get_course_classes(session, course_id)
    class_names = ", ".join(cl.class_name for cl in classes)
    total_students = sum(cl.student_count for cl in classes)

    # Get chapters from MySQL (primary source)
    chapters = await get_course_chapters(session, course_id)

    return CourseInfo(
        course_id=course.course_id,
        course_name=course.course_name,
        subject_id=course.subject_id,
        semester=course.semester,
        enrolled_number=course.enrolled_number,
        allowed_number=course.allowed_number,
        course_info=course.course_info,
        classes=classes,
        class_names=class_names,
        total_students=total_students,
        chapters=chapters,
    )


async def get_course_chapters(
    session: AsyncSession, course_id: str,
) -> list[ChapterInfo]:
    """Get chapters for a course from MySQL chapters table (primary source).

    Args:
        session: SQLAlchemy async session.
        course_id: Course ID.

    Returns:
        List of ChapterInfo.
    """
    result = await session.execute(
        select(Chapter)
        .where(Chapter.course_id == course_id)
        .order_by(Chapter.chapter_order)
    )
    rows = result.scalars().all()
    return [
        ChapterInfo(
            chapter_id=r.chapter_id,
            chapter_name=r.chapter_name,
            chapter_order=r.chapter_order,
            knowledge_point_count=0,
        )
        for r in rows
    ]


async def _get_chapters_from_neo4j(course_id: str) -> list[ChapterInfo]:
    """Query Neo4j for chapter nodes linked to a course.

    Falls back to empty list if Neo4j is unavailable.

    Args:
        course_id: Course ID to query chapters for.

    Returns:
        List of ChapterInfo.
    """
    try:
        from src.db.neo4j_client import get_neo4j_driver

        driver = get_neo4j_driver()
        query = """
            MATCH (c:Course {course_id: $course_id})-[:HAS_CHAPTER]->(ch:Chapter)
            OPTIONAL MATCH (ch)-[:CONTAINS_POINT]->(kp:KnowledgePoint)
            RETURN ch.chapter_id AS chapter_id,
                   ch.name AS chapter_name,
                   ch.order AS chapter_order,
                   count(kp) AS kp_count
            ORDER BY ch.order
        """
        async with driver.session() as neo4j_session:
            result = await neo4j_session.run(query, course_id=course_id)
            records = await result.data()

        return [
            ChapterInfo(
                chapter_id=r["chapter_id"],
                chapter_name=r["chapter_name"],
                chapter_order=r.get("chapter_order", 0) or 0,
                knowledge_point_count=r.get("kp_count", 0),
            )
            for r in records
        ]
    except Exception:
        return []
