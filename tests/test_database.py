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
