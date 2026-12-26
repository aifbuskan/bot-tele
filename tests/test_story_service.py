"""Story service tests use isolated SQLite files and frozen local time."""

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from database import db_init_database
from services import story_service
from services.story_service import MAX_STORY_LENGTH, StoryService


def test_stories_allow_multiple_entries_and_enforce_user_ownership(tmp_path):
    db_path = tmp_path / "stories.db"
    db_init_database(db_path)
    service = StoryService(db_path, "Asia/Jakarta")
    day = datetime(2026, 12, 3).date()

    first_id = service.add(10, day, "Story pertama")
    second_id = service.add(10, day, "Story kedua")
    service.add(20, day, "Milik pengguna lain")

    assert [row["id"] for row in service.list(10, day)] == [second_id, first_id]
    assert not service.edit(20, first_id, "Tidak boleh")
    assert not service.delete(20, first_id)
    assert service.edit(10, first_id, "Story diperbarui")
    assert service.list(10, day)[1]["note_text"] == "Story diperbarui"
    assert service.delete(10, second_id)


def test_stories_retain_access_to_legacy_daily_notes(tmp_path):
    db_path = tmp_path / "legacy.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO daily_notes (user_id, note_date, note_text) VALUES (?, ?, ?)",
            (42, "2026-12-03", "Story sebelum pembaruan"),
        )

    stories = StoryService(db_path, "Asia/Jakarta").list(42, datetime(2026, 12, 3).date())

    assert len(stories) == 1
    assert stories[0]["note_text"] == "Story sebelum pembaruan"


@pytest.mark.parametrize("text", ["", "   "])
def test_story_service_rejects_empty_text(tmp_path, text):
    service = StoryService(tmp_path / "stories.db", "Asia/Jakarta")

    with pytest.raises(ValueError, match="Teks story tidak boleh kosong"):
        service.add(42, datetime(2026, 12, 3).date(), text)


def test_story_service_enforces_text_limit(tmp_path):
    db_path = tmp_path / "stories.db"
    db_init_database(db_path)
    service = StoryService(db_path, "Asia/Jakarta")
    day = datetime(2026, 12, 3).date()

    story_id = service.add(42, day, "x" * MAX_STORY_LENGTH)
    with pytest.raises(ValueError, match="maksimal 3000"):
        service.add(42, day, "x" * (MAX_STORY_LENGTH + 1))

    assert service.list(42, day)[0]["id"] == story_id


def test_today_uses_configured_timezone(monkeypatch, tmp_path):
    class FrozenDateTime:
        @staticmethod
        def now(tz=None):
            utc_value = datetime(2026, 12, 2, 18, 30, tzinfo=ZoneInfo("UTC"))
            return utc_value.astimezone(tz)

    monkeypatch.setattr(story_service, "datetime", FrozenDateTime)
    service = StoryService(tmp_path / "stories.db", "Asia/Jakarta")

    assert service.today().isoformat() == "2026-12-03"
