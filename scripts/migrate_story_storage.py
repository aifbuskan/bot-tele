"""Back up SQLite and verify the legacy-compatible story storage."""

import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import DB_PATH  # noqa: E402
from database import db_init_database  # noqa: E402

LOGGER = logging.getLogger(__name__)


def backup_database(db_path: Path | str = DB_PATH) -> Path:
    """Create a consistent SQLite backup before the compatibility migration."""
    source_path = Path(db_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Database tidak ditemukan: {source_path}")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = source_path.with_name(f"{source_path.name}.pre-story-{timestamp}.bak")
    with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as backup:
        source.backup(backup)
    return backup_path


def migrate_story_storage(db_path: Path | str = DB_PATH) -> Path:
    """Back up first, then run the additive, idempotent schema initializer."""
    backup_path = backup_database(db_path)
    db_init_database(db_path)
    LOGGER.info("story_storage_ready backup=%s", backup_path.name)
    return backup_path


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    migrate_story_storage()
