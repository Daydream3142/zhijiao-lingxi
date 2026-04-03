"""Initialise MySQL tables and ChromaDB collections."""

import asyncio
import sys
from pathlib import Path

# Allow running as `python scripts/init_db.py` from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.chroma import init_chroma  # noqa: E402
from src.db.mysql import close_mysql, init_mysql  # noqa: E402


async def main() -> None:
    """Create all MySQL tables and ChromaDB collections."""
    print("=== Initialising MySQL tables ===")
    await init_mysql()
    print("MySQL tables created.")

    print("\n=== Initialising ChromaDB collections ===")
    init_chroma()
    print("ChromaDB collections created.")

    await close_mysql()
    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
