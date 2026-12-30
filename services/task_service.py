"""Task use cases; database implementation details stay behind this service."""

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from config import TZ
from database import (
    db_add_daily_note,
    db_add_task,
    db_add_task_once,
    db_add_tasks_once,
    db_archive_old_tasks,
    db_backup_database,
    db_delete_daily_note,
    db_delete_task,
    db_done_task,
    db_done_tasks,
    db_edit_daily_note,
    db_edit_task,
    db_get_monthly_recap_data,
    db_get_task_stats,
    db_list_all_archive,
    db_list_archive,
    db_list_archive_year,
    db_list_daily_notes,
    db_list_done_tasks,
    db_list_pending_tasks,
    db_list_tasks,
    db_prune_processed_updates,
)


class TaskService:
    """Apply task operations and user isolation for handlers."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = db_path

    def add(self, user_id: int, text: str) -> int:
        """Create a pending task."""
        return db_add_task(user_id, text, *self._path_args())

    def add_once(self, user_id: int, text: str, telegram_update_id: int) -> int | None:
        """Create a pending task only once for a Telegram update."""
        return db_add_task_once(user_id, text, telegram_update_id, *self._path_args())

    def add_many_once(
        self,
        user_id: int,
        texts: list[str],
        telegram_update_id: int,
        due_date: str | None = None,
    ) -> list[int] | None:
        """Create multiple pending tasks only once for a Telegram update."""
        return db_add_tasks_once(
            user_id, texts, telegram_update_id, *self._path_args(), due_date=due_date
        )

    def list_active(self, user_id: int) -> list[dict[str, Any]]:
        """List active tasks owned by a user."""
        return (
            db_list_tasks(user_id, db_path=self.db_path) if self.db_path else db_list_tasks(user_id)
        )

    def mark_done(self, user_id: int, task_id: int) -> bool:
        """Mark a task done only when it belongs to the user."""
        return db_done_task(user_id, task_id, *self._path_args())

    def mark_many_done(self, user_id: int, task_ids: list[int]) -> dict[str, list[int]]:
        """Mark several owned tasks done in one transaction."""
        return db_done_tasks(user_id, task_ids, *self._path_args())

    def edit(self, user_id: int, task_id: int, text: str) -> bool:
        """Edit a task only when it belongs to the user."""
        return db_edit_task(user_id, task_id, text, *self._path_args())

    def stats(self, user_id: int) -> dict[str, int]:
        """Return active and archived task counts for one user."""
        return db_get_task_stats(user_id, *self._path_args())

    def monthly_recap_data(self, user_id: int, month: str, today: date) -> dict[str, Any]:
        """Return task and story context for one user in a YYYY or YYYY-MM period."""
        if len(month) == 4:
            first_day = date(int(month), 1, 1)
            next_period = date(int(month) + 1, 1, 1) if int(month) < 9999 else date.max
            end_day = today + timedelta(days=1) if int(month) == today.year else next_period
        else:
            first_day = date.fromisoformat(f"{month}-01")
            if first_day.month == 12:
                next_period = date(first_day.year + 1, 1, 1)
            else:
                next_period = date(first_day.year, first_day.month + 1, 1)
            end_day = today + timedelta(days=1) if month == today.strftime("%Y-%m") else next_period
        local_zone = ZoneInfo(TZ)
        start_utc = datetime.combine(first_day, time.min, tzinfo=local_zone).astimezone(
            timezone.utc
        )
        end_utc = datetime.combine(end_day, time.min, tzinfo=local_zone).astimezone(timezone.utc)
        return db_get_monthly_recap_data(
            user_id,
            start_utc.strftime("%Y-%m-%d %H:%M:%S"),
            end_utc.strftime("%Y-%m-%d %H:%M:%S"),
            first_day.isoformat(),
            end_day.isoformat(),
            *self._path_args(),
        )

    def add_daily_note(self, user_id: int, note_date: str, text: str) -> int:
        """Save a dated note for one user."""
        return db_add_daily_note(user_id, note_date, text, *self._path_args())

    def list_daily_notes(self, user_id: int, note_date: str) -> list[dict[str, Any]]:
        """List one user's notes for a date."""
        return db_list_daily_notes(user_id, note_date, *self._path_args())

    def edit_daily_note(self, user_id: int, note_id: int, text: str) -> bool:
        """Edit one note only when it belongs to the user."""
        return db_edit_daily_note(user_id, note_id, text, *self._path_args())

    def delete_daily_note(self, user_id: int, note_id: int) -> bool:
        """Delete one note only when it belongs to the user."""
        return db_delete_daily_note(user_id, note_id, *self._path_args())

    def delete(self, user_id: int, task_id: int) -> bool:
        """Delete a task only when it belongs to the user."""
        return db_delete_task(user_id, task_id, *self._path_args())

    def list_archive_month(self, user_id: int, month: str) -> list[dict[str, Any]]:
        """List archived tasks for one user and month."""
        return db_list_archive(user_id, month, *self._path_args())

    def list_archive_year(self, user_id: int, year: int) -> list[dict[str, Any]]:
        """List archived tasks for one user and year."""
        return db_list_archive_year(user_id, year, *self._path_args())

    def list_all_archive(self, user_id: int) -> list[dict[str, Any]]:
        """List all active and archived tasks for one user."""
        return db_list_all_archive(user_id, *self._path_args())

    def list_pending(self, user_id: int) -> list[dict[str, Any]]:
        """List active pending tasks owned by a user."""
        return db_list_pending_tasks(user_id, *self._path_args())

    def list_done(self, user_id: int) -> list[dict[str, Any]]:
        """List all completed tasks owned by a user."""
        return db_list_done_tasks(user_id, *self._path_args())

    def archive_old_tasks(self) -> int:
        """Archive old tasks in one database transaction."""
        return db_archive_old_tasks(*self._path_args())

    def backup_database(self) -> dict[str, int | str]:
        """Create a consistent SQLite backup for scheduled recovery."""
        return db_backup_database(*self._path_args())

    def prune_processed_updates(self, retention_days: int = 90) -> int:
        """Prune old /add idempotency receipts after the retry retention period."""
        return db_prune_processed_updates(retention_days, *self._path_args())

    def _path_args(self) -> tuple:
        return (self.db_path,) if self.db_path is not None else ()
