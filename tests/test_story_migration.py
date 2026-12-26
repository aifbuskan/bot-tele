"""Compatibility migration tests verify backup creation before initialization."""

import sqlite3

import pytest

from database import db_init_database
from scripts.migrate_story_storage import migrate_story_storage


def test_story_migration_backs_up_and_preserves_legacy_data(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO daily_notes (user_id, note_date, note_text) VALUES (?, ?, ?)",
            (42, "2026-12-03", "Tetap tersimpan"),
        )

    backup_path = migrate_story_storage(db_path)

    assert backup_path.is_file()
    with sqlite3.connect(backup_path) as backup:
        assert backup.execute(
            "SELECT note_text FROM daily_notes WHERE user_id = ?", (42,)
        ).fetchone() == ("Tetap tersimpan",)
    with sqlite3.connect(db_path) as current:
        assert current.execute(
            "SELECT note_text FROM daily_notes WHERE user_id = ?", (42,)
        ).fetchone() == ("Tetap tersimpan",)


def test_story_migration_requires_existing_database(tmp_path):
    missing_db = tmp_path / "missing.db"

    with pytest.raises(FileNotFoundError) as error:
        migrate_story_storage(missing_db)
    assert str(missing_db) in str(error.value)
