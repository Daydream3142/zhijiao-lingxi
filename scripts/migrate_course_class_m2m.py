"""Migration: Course-Class many-to-many refactor.

1. Create course_classes association table.
2. Migrate existing data from Course.class_id and ClassInfo.course_id.
3. Drop the old FK/columns.

Safe to re-run (idempotent).
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from src.db.mysql import _engine, init_mysql  # noqa: E402


async def main() -> None:
    """Run the migration."""
    # Ensure new tables (course_classes) exist via ORM metadata
    await init_mysql()
    print("ORM tables synced (course_classes created if missing).")

    async with _engine.begin() as conn:
        # Check if old columns exist before migrating
        cols_courses = await conn.execute(text(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'courses' AND COLUMN_NAME = 'class_id'"
        ))
        has_course_class_id = cols_courses.first() is not None

        cols_class = await conn.execute(text(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'class_info' AND COLUMN_NAME = 'course_id'"
        ))
        has_class_course_id = cols_class.first() is not None

        # Migrate existing data into course_classes
        if has_course_class_id:
            print("Migrating Course.class_id -> course_classes ...")
            await conn.execute(text(
                "INSERT IGNORE INTO course_classes (course_id, class_id) "
                "SELECT course_id, class_id FROM courses "
                "WHERE class_id IS NOT NULL AND class_id != ''"
            ))
            # Drop column
            # First check for FK constraints
            fk_rows = await conn.execute(text(
                "SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'courses' "
                "AND COLUMN_NAME = 'class_id' AND REFERENCED_TABLE_NAME IS NOT NULL"
            ))
            for row in fk_rows:
                await conn.execute(text(f"ALTER TABLE courses DROP FOREIGN KEY {row[0]}"))
            await conn.execute(text("ALTER TABLE courses DROP COLUMN class_id"))
            print("  Dropped courses.class_id")

        if has_class_course_id:
            print("Migrating ClassInfo.course_id -> course_classes ...")
            await conn.execute(text(
                "INSERT IGNORE INTO course_classes (course_id, class_id) "
                "SELECT course_id, class_id FROM class_info "
                "WHERE course_id IS NOT NULL AND course_id != ''"
            ))
            # Drop FK + column
            fk_rows = await conn.execute(text(
                "SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'class_info' "
                "AND COLUMN_NAME = 'course_id' AND REFERENCED_TABLE_NAME IS NOT NULL"
            ))
            for row in fk_rows:
                await conn.execute(text(f"ALTER TABLE class_info DROP FOREIGN KEY {row[0]}"))
            await conn.execute(text("ALTER TABLE class_info DROP COLUMN course_id"))
            print("  Dropped class_info.course_id")

    await _engine.dispose()
    print("\nMigration complete!")


if __name__ == "__main__":
    asyncio.run(main())
