"""Story use cases backed by the legacy-compatible daily_notes table."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from config import DB_PATH, TZ
from database import (
    db_add_story,
    db_delete_story,
    db_edit_story,
    db_list_stories,
    db_list_stories_period,
)

MAX_STORY_LENGTH = 3000


class StoryService:
    """Validate story data and apply per-user story operations."""

    def __init__(self, db_path: Path | str = DB_PATH, timezone: str = TZ) -> None:
        self.db_path = db_path
        self.timezone = ZoneInfo(timezone)

    def today(self) -> date:
        """Return today's date in the configured application timezone."""
        return datetime.now(self.timezone).date()

    def validate_date(self, story_date: date) -> date:
        """Reject invalid dates and return the validated date."""
        if not isinstance(story_date, date):
            raise ValueError("Tanggal tidak valid. Gunakan format YYYY-MM-DD.")
        return story_date

    def add(self, user_id: int, story_date: date, text: str) -> int:
        """Save a story for one user and date."""
        self._validate_text(text)
        story_date = self.validate_date(story_date)
        return db_add_story(user_id, story_date.isoformat(), text, self.db_path)

    def list(self, user_id: int, story_date: date) -> list[dict[str, Any]]:
        """List one user's stories for a date."""
        story_date = self.validate_date(story_date)
        return db_list_stories(user_id, story_date.isoformat(), self.db_path)

    def list_period(self, user_id: int, period: str) -> list[dict[str, Any]]:
        """List one user's stories for a YYYY year or YYYY-MM month period."""
        if len(period) == 4:
            start = date(int(period), 1, 1)
            if start.year == 9999:
                end_text = "10000-01-01"
            else:
                end = date(start.year + 1, 1, 1)
                end_text = end.isoformat()
        else:
            start = date.fromisoformat(f"{period}-01")
            if start.month == 12:
                end = date(start.year + 1, 1, 1)
            else:
                end = date(start.year, start.month + 1, 1)
            end_text = end.isoformat()
        if len(period) == 4 and start.year == 9999:
            end_text = "10000-01-01"
        return db_list_stories_period(user_id, start.isoformat(), end_text, self.db_path)

    def edit(self, user_id: int, story_id: int, text: str) -> bool:
        """Update a story only when it belongs to the user."""
        self._validate_text(text)
        return db_edit_story(user_id, story_id, text, self.db_path)

    def delete(self, user_id: int, story_id: int) -> bool:
        """Delete a story only when it belongs to the user."""
        return db_delete_story(user_id, story_id, self.db_path)

    @staticmethod
    def _validate_text(text: str) -> None:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Teks story tidak boleh kosong.")
        if len(text) > MAX_STORY_LENGTH:
            raise ValueError("Story maksimal 3000 karakter.")
