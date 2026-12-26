"""Story use cases backed by the legacy-compatible daily_notes table."""

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from config import DB_PATH, TZ
from database import db_add_story, db_delete_story, db_edit_story, db_list_stories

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
