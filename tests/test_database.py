"""Unit test database."""

# sqlite3 dipakai test untuk menyisipkan data lama sebagai skenario arsip.
import sqlite3

import pytest

# Semua aksi database diuji melalui fungsi publik, bukan query langsung.
import database
from database import (
    db_add_task,
    db_archive_old_tasks,
    db_delete_task,
    db_done_task,
    db_init_database,
    db_list_archive,
    db_list_archive_year,
    db_list_done_tasks,
    db_list_tasks,
)


def test_database_connections_are_closed(tmp_path, monkeypatch):
    db_path = tmp_path / "todo.db"
    connections = []
    original_connect = sqlite3.connect

    def tracking_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        connections.append(connection)
        return connection

    monkeypatch.setattr(database.sqlite3, "connect", tracking_connect)

    db_init_database(db_path)
    db_add_task(10, "Koneksi ditutup", db_path)

    assert len(connections) == 2
    for connection in connections:
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")


def test_crud_and_user_isolation(tmp_path):
    # tmp_path menyediakan database terpisah untuk setiap pengujian.
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    # User 10 menambah task dan menandainya selesai.
    task_id = db_add_task(10, "Belajar", db_path)
    db_add_task(20, "Kerja", db_path)

    assert db_done_task(10, task_id, db_path)
    assert db_list_tasks(10, db_path=db_path)[0]["status"] == "done"
    # Task user 20 tidak boleh ikut terlihat pada query user 10.
    assert len(db_list_tasks(20, db_path=db_path)) == 1

    # User lain tidak dapat mengubah atau menghapus task milik user 10.
    assert not db_done_task(20, task_id, db_path)
    assert db_delete_task(10, task_id, db_path)
    assert db_list_tasks(10, db_path=db_path) == []


def test_month_archive_and_access(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    # Buat task lama secara eksplisit untuk memicu query arsip bulanan.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO tasks (user_id, task_text, status, created_at) "
            "VALUES (?, ?, 'pending', '2025-09-10 10:00:00')",
            (10, "Lama"),
        )

    # Seluruh task lama dipindahkan dalam satu operasi arsip.
    assert db_archive_old_tasks(db_path) == 1
    archive = db_list_archive(10, "2025-09", db_path)
    assert len(archive) == 1
    assert archive[0]["task_text"] == "Lama"
    assert db_list_tasks(10, db_path=db_path) == []
    # Menjalankan job lagi tidak boleh membuat salinan arsip tambahan.
    assert db_archive_old_tasks(db_path) == 0
    assert len(db_list_archive(10, "2025-09", db_path)) == 1


def test_year_archive_filters_by_year_and_user(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO tasks_archive "
            "(original_id, user_id, task_text, status, created_at) "
            "VALUES (?, ?, ?, 'done', ?)",
            [
                (1, 10, "Jan", "2026-01-03 10:00:00"),
                (2, 10, "Nov", "2026-11-03 10:00:00"),
                (3, 10, "Tahun lalu", "2025-12-03 10:00:00"),
                (4, 20, "User lain", "2026-05-03 10:00:00"),
            ],
        )

    tasks = db_list_archive_year(10, 2026, db_path)

    assert [task["task_text"] for task in tasks] == ["Jan", "Nov"]


def test_list_done_tasks_includes_active_and_archived_for_user(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    active_done_id = db_add_task(10, "Selesai aktif", db_path)
    assert db_done_task(10, active_done_id, db_path)
    db_add_task(10, "Masih pending", db_path)

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO tasks_archive "
            "(original_id, user_id, task_text, status, created_at, done_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (101, 10, "Selesai arsip", "done", "2025-09-10 10:00:00", "2025-09-11 10:00:00"),
                (202, 20, "Task user lain", "done", "2025-09-10 10:00:00", "2025-09-11 10:00:00"),
                (303, 10, "Pending arsip", "pending", "2025-09-10 10:00:00", None),
            ],
        )

    completed = db_list_done_tasks(10, db_path)

    assert {task["task_text"] for task in completed} == {"Selesai aktif", "Selesai arsip"}
    assert all(task["status"] == "done" for task in completed)
    assert {task["source"] for task in completed} == {"active", "archive"}


def test_archive_month_includes_active_and_archived_tasks(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    active_id = db_add_task(10, "Masih aktif November", db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET created_at = '2026-11-15 10:00:00' WHERE id = ?",
            (active_id,),
        )
        conn.execute(
            "INSERT INTO tasks_archive "
            "(original_id, user_id, task_text, status, created_at) "
            "VALUES (?, ?, 'Sudah diarsipkan', 'done', '2026-11-20 10:00:00')",
            (99, 10),
        )
        conn.execute(
            "INSERT INTO tasks_archive "
            "(original_id, user_id, task_text, status, created_at) "
            "VALUES (?, ?, 'Task user lain', 'done', '2026-11-20 10:00:00')",
            (100, 20),
        )

    tasks = db_list_archive(10, "2026-11", db_path)

    assert {task["task_text"] for task in tasks} == {
        "Masih aktif November",
        "Sudah diarsipkan",
    }
    assert {task["source"] for task in tasks} == {"active", "archive"}
