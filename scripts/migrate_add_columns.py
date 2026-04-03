"""Migration: Add missing columns to lesson_plans table.

Adds outline_id and lecture_title columns that were added to the ORM model
but not to the existing MySQL table (CREATE_ALL only creates new tables,
it does not ALTER existing ones).

Safe to re-run (idempotent).
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from src.db.mysql import _engine, init_mysql  # noqa: E402


async def _column_exists(conn, table: str, column: str) -> bool:
    """Check whether a column exists in a table."""
    result = await conn.execute(text(
        "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() "
        "AND TABLE_NAME = :table AND COLUMN_NAME = :column"
    ), {"table": table, "column": column})
    return result.first() is not None


async def main() -> None:
    """Run the migration."""
    await init_mysql()
    print("ORM tables synced.")

    async with _engine.begin() as conn:
        # outline_id VARCHAR(32) NULL
        if not await _column_exists(conn, "lesson_plans", "outline_id"):
            await conn.execute(text(
                "ALTER TABLE lesson_plans ADD COLUMN outline_id VARCHAR(32) NULL"
            ))
            print("Added column: lesson_plans.outline_id")
        else:
            print("Column lesson_plans.outline_id already exists — skipped.")

        # lecture_title VARCHAR(128) NULL
        if not await _column_exists(conn, "lesson_plans", "lecture_title"):
            await conn.execute(text(
                "ALTER TABLE lesson_plans ADD COLUMN lecture_title VARCHAR(128) NULL"
            ))
            print("Added column: lesson_plans.lecture_title")
        else:
            print("Column lesson_plans.lecture_title already exists — skipped.")

    print("Migration complete.")


if __name__ == "__main__":
    asyncio.run(main())
