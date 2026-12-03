"""Task use cases; database implementation details stay behind this service."""

from pathlib import Path
from typing import Any

from database import (
    db_add_task,
    db_add_task_once,
    db_add_tasks_once,
    db_archive_old_tasks,
    db_delete_task,
    db_done_task,
    db_list_archive,
    db_list_archive_year,
    db_list_done_tasks,
    db_list_tasks,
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
        self, user_id: int, texts: list[str], telegram_update_id: int
    ) -> list[int] | None:
        """Create multiple pending tasks only once for a Telegram update."""
        return db_add_tasks_once(user_id, texts, telegram_update_id, *self._path_args())

    def list_active(self, user_id: int) -> list[dict[str, Any]]:
        """List active tasks owned by a user."""
        return (
            db_list_tasks(user_id, db_path=self.db_path) if self.db_path else db_list_tasks(user_id)
        )

    def mark_done(self, user_id: int, task_id: int) -> bool:
        """Mark a task done only when it belongs to the user."""
        return db_done_task(user_id, task_id, *self._path_args())

    def delete(self, user_id: int, task_id: int) -> bool:
        """Delete a task only when it belongs to the user."""
        return db_delete_task(user_id, task_id, *self._path_args())

    def list_archive_month(self, user_id: int, month: str) -> list[dict[str, Any]]:
        """List archived tasks for one user and month."""
        return db_list_archive(user_id, month, *self._path_args())

    def list_archive_year(self, user_id: int, year: int) -> list[dict[str, Any]]:
        """List archived tasks for one user and year."""
        return db_list_archive_year(user_id, year, *self._path_args())

    def list_done(self, user_id: int) -> list[dict[str, Any]]:
        """List all completed tasks owned by a user."""
        return db_list_done_tasks(user_id, *self._path_args())

    def archive_old_tasks(self) -> int:
        """Archive old tasks in one database transaction."""
        return db_archive_old_tasks(*self._path_args())

    def _path_args(self) -> tuple:
        return (self.db_path,) if self.db_path is not None else ()
