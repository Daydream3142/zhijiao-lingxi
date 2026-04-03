"""Import service: bulk import students, scores, and answers from Excel."""

from __future__ import annotations

import io
import json
import uuid
from datetime import datetime, timezone

from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mongodb import get_mongo_db
from src.db.mysql import ClassInfo, ClassStudent, StudentAnswer, async_session_factory
from src.utils.logger import get_logger

logger = get_logger(__name__)


async def import_students(file_bytes: bytes, class_id: str) -> int:
    """Import students from Excel into a class.

    Expected columns: student_number, student_name, student_id (user_id).

    Args:
        file_bytes: Excel file content.
        class_id: Target class ID.

    Returns:
        Number of students imported.
    """
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True)
    ws = wb.active
    if ws is None:
        return 0

    rows = list(ws.iter_rows(min_row=2, values_only=True))
    count = 0

    async with async_session_factory() as session:
        async with session.begin():
            for row in rows:
                if not row or len(row) < 3:
                    continue
                student_number = str(row[0] or "")
                student_name = str(row[1] or "")
                student_id = str(row[2] or "")
                if not student_number or not student_name:
                    continue

                # Check for duplicate
                existing = await session.execute(
                    select(ClassStudent).where(
                        ClassStudent.class_id == class_id,
                        ClassStudent.student_id == student_id,
                    )
                )
                if existing.scalar_one_or_none():
                    continue

                session.add(ClassStudent(
                    class_id=class_id,
                    student_id=student_id,
                    student_name=student_name,
                    student_number=student_number,
                ))
                count += 1

            # Update student count
            cls_result = await session.execute(
                select(ClassInfo).where(ClassInfo.class_id == class_id)
            )
            cls = cls_result.scalar_one_or_none()
            if cls:
                cls.student_count = cls.student_count + count

    wb.close()
    return count


async def import_answers(file_bytes: bytes, exam_set_id: str) -> int:
    """Import student answers from Excel.

    Expected columns: student_id, student_name, Q1_answer, Q2_answer, ...

    Args:
        file_bytes: Excel file content.
        exam_set_id: Target exam set ID.

    Returns:
        Number of answer records imported.
    """
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True)
    ws = wb.active
    if ws is None:
        return 0

    headers = [str(c.value or "") for c in next(ws.iter_rows(min_row=1, max_row=1))]
    answer_cols = [h for h in headers[2:] if h]  # skip student_id, student_name

    rows = list(ws.iter_rows(min_row=2, values_only=True))
    count = 0

    async with async_session_factory() as session:
        async with session.begin():
            for row in rows:
                if not row or len(row) < 3:
                    continue
                student_id = str(row[0] or "")
                student_name = str(row[1] or "")
                answers = {}
                for i, col_name in enumerate(answer_cols):
                    val = row[i + 2] if (i + 2) < len(row) else ""
                    answers[col_name] = str(val or "")

                answer_id = uuid.uuid4().hex[:16]
                session.add(StudentAnswer(
                    answer_id=answer_id,
                    exam_set_id=exam_set_id,
                    student_id=student_id,
                    student_name=student_name,
                    answers=json.dumps(answers, ensure_ascii=False),
                    status="pending",
                ))
                count += 1

    wb.close()
    return count


async def import_scores(file_bytes: bytes, course_id: str) -> int:
    """Import scores from Excel (placeholder).

    Args:
        file_bytes: Excel file content.
        course_id: Target course ID.

    Returns:
        Number of score records imported.
    """
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True)
    ws = wb.active
    if ws is None:
        return 0
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    wb.close()
    logger.info("Score import: %d rows for course %s (stub)", len(rows), course_id)
    return len(rows)


def get_import_template(template_type: str) -> bytes:
    """Generate an Excel template for download.

    Args:
        template_type: One of 'students', 'answers', 'scores'.

    Returns:
        Excel file bytes.
    """
    wb = Workbook()
    ws = wb.active
    if ws is None:
        ws = wb.create_sheet()

    if template_type == "students":
        ws.append(["学号", "姓名", "用户ID"])
        ws.append(["2021001", "示例学生", "USR_S001"])
    elif template_type == "answers":
        ws.append(["学生ID", "姓名", "Q001", "Q002", "Q003"])
        ws.append(["USR_S001", "示例学生", "A", "B", "答案内容"])
    elif template_type == "scores":
        ws.append(["学生ID", "姓名", "成绩"])
        ws.append(["USR_S001", "示例学生", "85"])
    else:
        ws.append(["未知模板类型"])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.read()
