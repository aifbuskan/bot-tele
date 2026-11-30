"""Unit test database."""

import sqlite3

from database import (
    db_add_task,
    db_archive_old_tasks,
    db_delete_task,
    db_done_task,
    db_init_database,
    db_list_archive,
    db_list_tasks,
)


def test_crud_and_user_isolation(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    task_id = db_add_task(10, "Belajar", db_path)
    db_add_task(20, "Kerja", db_path)

    assert db_done_task(10, task_id, db_path)
    assert db_list_tasks(10, db_path=db_path)[0]["status"] == "done"
    assert len(db_list_tasks(20, db_path=db_path)) == 1

    assert not db_done_task(20, task_id, db_path)
    assert db_delete_task(10, task_id, db_path)
    assert db_list_tasks(10, db_path=db_path) == []


def test_month_archive_and_access(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO tasks (user_id, task_text, status, created_at) "
            "VALUES (?, ?, 'pending', '2025-09-10 10:00:00')",
            (10, "Lama"),
        )

    assert db_archive_old_tasks(db_path) == 1
    archive = db_list_archive(10, "2025-09", db_path)
    assert len(archive) == 1
    assert archive[0]["task_text"] == "Lama"
    assert db_list_tasks(10, db_path=db_path) == []
