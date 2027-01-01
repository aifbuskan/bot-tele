"""Unit test database."""

# sqlite3 dipakai test untuk menyisipkan data lama sebagai skenario arsip.
import sqlite3
import stat
from datetime import date

import pytest

# Semua aksi database diuji melalui fungsi publik, bukan query langsung.
import database
import services.task_service as task_service_module
from database import (
    db_add_daily_note,
    db_add_task,
    db_add_task_once,
    db_add_tasks_once,
    db_archive_old_tasks,
    db_backup_database,
    db_connect,
    db_delete_daily_note,
    db_delete_task,
    db_done_task,
    db_done_tasks,
    db_edit_daily_note,
    db_edit_task,
    db_get_monthly_recap_data,
    db_get_operational_metrics,
    db_get_task_stats,
    db_init_database,
    db_list_all_archive,
    db_list_archive,
    db_list_archive_year,
    db_list_daily_notes,
    db_list_done_tasks,
    db_list_pending_tasks,
    db_list_tasks,
    db_migrate_monthly_task_ids,
    db_prune_processed_updates,
)
from services.task_service import TaskService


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


def test_database_uses_wal_normal_sync_and_busy_timeout(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    with db_connect(db_path) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_database_logs_connection_open_and_close_durations(tmp_path, caplog):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    with caplog.at_level("INFO", logger="latency"):
        db_list_tasks(10, db_path=db_path)

    assert "event=db_start" in caplog.text
    assert "event=db_connection_opened" in caplog.text
    assert "event=db_connection_closed" in caplog.text
    assert "event=db_end" in caplog.text
    assert "duration_ms=" in caplog.text


def test_performance_indexes_are_created_additively(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    db_init_database(db_path)

    with db_connect(db_path) as conn:
        indexes = {
            row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }

    assert {
        "idx_tasks_user_status",
        "idx_tasks_user_created",
        "idx_tasks_user_due",
        "idx_archive_user_archived",
        "idx_archive_user_original",
        "idx_daily_notes_user_date",
        "idx_processed_updates_processed",
    } <= indexes


def test_processed_update_pruning_and_operational_metrics(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with db_connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO processed_updates (update_id, processed_at) VALUES (?, ?)",
            [
                (100, "2000-01-01 00:00:00"),
                (101, "2099-01-01 00:00:00"),
            ],
        )
    db_add_task(10, "Active task", db_path)

    assert db_prune_processed_updates(90, db_path) == 1
    metrics = db_get_operational_metrics(db_path)

    assert metrics["database_bytes"] > 0
    assert metrics["wal_bytes"] >= 0
    assert metrics["processed_updates"] == 1
    assert metrics["active_tasks"] == 1
    assert metrics["archived_tasks"] == 0


def test_database_backup_is_consistent_and_replaced(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    db_add_task(10, "Keep this task", db_path)

    backup = db_backup_database(db_path)
    backup_path = tmp_path / backup["file"]

    assert backup_path.is_file()
    assert backup["size_bytes"] == backup_path.stat().st_size
    assert stat.S_IMODE(backup_path.stat().st_mode) == 0o600
    with sqlite3.connect(backup_path) as conn:
        assert conn.execute("SELECT task_text FROM tasks WHERE user_id = 10").fetchone()[0] == (
            "Keep this task"
        )

    db_add_task(10, "Next daily snapshot", db_path)
    second_backup = db_backup_database(db_path)

    assert second_backup["file"] == backup["file"]
    with sqlite3.connect(backup_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id = 10").fetchone()[0] == 2
    assert not (tmp_path / "todo.db.backup.tmp").exists()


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


def test_marking_done_again_preserves_original_completion_time(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    task_id = db_add_task(10, "Selesaikan laporan", db_path)
    assert db_done_task(10, task_id, db_path)
    first_done_at = "2024-01-02 03:04:05"
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE tasks SET done_at = ? WHERE id = ?", (first_done_at, task_id))

    assert db_done_task(10, task_id, db_path)

    assert db_list_tasks(10, db_path=db_path)[0]["done_at"] == first_done_at


def test_done_tasks_supports_multiple_ids_and_user_isolation(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    first_id = db_add_task(10, "Pertama", db_path)
    second_id = db_add_task(10, "Kedua", db_path)
    other_id = db_add_task(20, "Milik lain", db_path)

    result = db_done_tasks(10, [first_id, second_id, other_id, 999], db_path)

    assert result == {
        "done": [first_id, second_id],
        "not_found": [other_id, 999],
    }
    tasks = db_list_tasks(10, db_path=db_path)
    assert all(task["status"] == "done" for task in tasks)
    assert db_list_tasks(20, db_path=db_path)[0]["status"] == "pending"


def test_list_pending_tasks_filters_status_and_user(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    pending_id = db_add_task(10, "Masih pending", db_path)
    done_id = db_add_task(10, "Sudah selesai", db_path)
    db_add_task(20, "Pending milik lain", db_path)
    assert db_done_task(10, done_id, db_path)

    pending = db_list_pending_tasks(10, db_path=db_path)

    assert [task["id"] for task in pending] == [pending_id]
    assert pending[0]["task_text"] == "Masih pending"


def test_edit_task_enforces_user_ownership(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    task_id = db_add_task(10, "Teks lama", db_path)

    assert not db_edit_task(20, task_id, "Tidak boleh", db_path)
    assert db_edit_task(10, task_id, "Teks baru", db_path)
    assert db_list_tasks(10, db_path=db_path)[0]["task_text"] == "Teks baru"


def test_add_task_once_deduplicates_telegram_update(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    first_id = db_add_task_once(10, "Task masuk", 987654, db_path)
    duplicate_id = db_add_task_once(10, "Task masuk duplikat", 987654, db_path)

    assert first_id is not None
    assert duplicate_id is None
    tasks = db_list_tasks(10, db_path=db_path)
    assert len(tasks) == 1
    assert tasks[0]["id"] == first_id
    assert tasks[0]["task_text"] == "Task masuk"


def test_database_init_migrates_existing_tasks_without_data_loss(tmp_path):
    db_path = tmp_path / "todo.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE tasks ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
            "task_text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', "
            "created_at TEXT NOT NULL DEFAULT (datetime('now')), done_at TEXT)"
        )
        conn.execute("INSERT INTO tasks (user_id, task_text) VALUES (10, 'Task lama')")

    db_init_database(db_path)
    db_init_database(db_path)

    tasks = db_list_tasks(10, db_path=db_path)
    assert len(tasks) == 1
    assert tasks[0]["task_text"] == "Task lama"
    assert tasks[0]["due_date"] is None
    assert db_add_task_once(10, "Task baru", 987655, db_path) is not None
    assert db_add_daily_note(10, "2026-12-03", "Catatan migrasi", db_path) > 0


def test_add_task_once_remains_deduplicated_after_task_deletion(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    task_id = db_add_task_once(10, "Task masuk", 987656, db_path)
    assert task_id is not None
    assert db_delete_task(10, task_id, db_path)

    assert db_add_task_once(10, "Task masuk ulang", 987656, db_path) is None
    assert db_list_tasks(10, db_path=db_path) == []


def test_delete_task_compacts_active_ids_across_users(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    first_id = db_add_task(10, "Task pertama", db_path)
    deleted_id = db_add_task(20, "Task dihapus", db_path)
    third_id = db_add_task(10, "Task ketiga", db_path)
    fourth_id = db_add_task(20, "Task keempat", db_path)

    assert db_delete_task(20, deleted_id, db_path)

    user_10_tasks = db_list_tasks(10, db_path=db_path)
    user_20_tasks = db_list_tasks(20, db_path=db_path)
    assert [(task["id"], task["task_text"]) for task in user_10_tasks] == [
        (first_id, "Task pertama"),
        (2, "Task ketiga"),
    ]
    assert [(task["id"], task["task_text"]) for task in user_20_tasks] == [
        (3, "Task keempat"),
    ]
    assert db_add_task(10, "Task berikutnya", db_path) == 4
    assert third_id == 3
    assert fourth_id == 4


def test_add_tasks_once_inserts_batch_and_deduplicates_whole_update(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    task_ids = db_add_tasks_once(10, ["Task 1", "Task 2", "Task 3"], 987657, db_path)
    duplicate_ids = db_add_tasks_once(10, ["Task lain"], 987657, db_path)

    assert task_ids is not None
    assert len(task_ids) == 3
    assert duplicate_ids is None
    tasks = db_list_tasks(10, db_path=db_path)
    assert [task["task_text"] for task in tasks] == ["Task 1", "Task 2", "Task 3"]


def test_add_tasks_persists_deadline_and_archive_keeps_it(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    task_ids = db_add_tasks_once(10, ["Task bertenggat"], 987661, db_path, due_date="2026-12-10")
    assert task_ids is not None
    tasks = db_list_tasks(10, db_path=db_path)
    assert tasks[0]["due_date"] == "2026-12-10"

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET created_at = '2025-01-03 10:00:00' WHERE id = ?",
            (task_ids[0],),
        )
        conn.execute("UPDATE task_id_period SET month = '2000-01' WHERE singleton = 1")
    db_archive_old_tasks(db_path)

    archived = db_list_archive(10, "2025-01", db_path)
    assert archived[0]["due_date"] == "2026-12-10"


def test_archive_keeps_completion_timestamp_across_year_boundary(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    task_id = db_add_task(10, "Tugas akhir tahun", db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET status = 'done', created_at = ?, done_at = ? WHERE id = ?",
            ("2025-12-31 16:00:00", "2025-12-31 17:30:00", task_id),
        )
        conn.execute("UPDATE task_id_period SET month = '2000-01' WHERE singleton = 1")

    assert db_archive_old_tasks(db_path) == 1

    archived = db_list_archive(10, "2025-12", db_path)
    assert archived[0]["done_at"] == "2025-12-31 17:30:00"
    assert db_list_tasks(10, db_path=db_path) == []


def test_public_archive_moves_old_task_even_when_period_marker_is_current(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    old_task_id = db_add_task(10, "Task lama belum diarsip", db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET created_at = '2000-01-02 10:00:00' WHERE id = ?",
            (old_task_id,),
        )
        conn.execute(
            "UPDATE task_id_period SET month = strftime('%Y-%m', 'now', 'localtime') "
            "WHERE singleton = 1"
        )

    assert db_archive_old_tasks(db_path) == 1
    assert db_list_tasks(10, db_path=db_path) == []
    archived = db_list_archive(10, "2000-01", db_path)
    assert len(archived) == 1
    assert archived[0]["task_text"] == "Task lama belum diarsip"


def test_archiving_old_month_resets_active_task_ids(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    old_task_id = db_add_task(10, "Task bulan lalu", db_path)
    current_task_id = db_add_task(10, "Task bulan ini", db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET created_at = '2020-12-15 10:00:00' WHERE id = ?",
            (old_task_id,),
        )
        conn.execute("UPDATE task_id_period SET month = '2000-01' WHERE singleton = 1")

    assert db_archive_old_tasks(db_path) == 1

    current_tasks = db_list_tasks(10, db_path=db_path)
    assert current_task_id == 2
    assert current_tasks[0]["id"] == 1
    assert current_tasks[0]["task_text"] == "Task bulan ini"
    with sqlite3.connect(db_path) as conn:
        archived = conn.execute("SELECT original_id, task_text FROM tasks_archive").fetchone()
    assert archived == (old_task_id, "Task bulan lalu")
    assert db_add_task_once(10, "Task berikutnya", 987658, db_path) == 2


def test_month_transition_resets_sequence_when_previous_month_is_empty(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO tasks (id, user_id, task_text) VALUES (9, 10, 'Task sementara')")
        conn.execute("DELETE FROM tasks")
        conn.execute("UPDATE task_id_period SET month = '2000-01' WHERE singleton = 1")

    assert db_archive_old_tasks(db_path) == 0
    assert db_add_task_once(10, "Task bulan ini", 987660, db_path) == 1


def test_monthly_id_migration_archives_and_renumbers_legacy_tasks(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, user_id, task_text, created_at) "
            "VALUES (7, 10, 'Task bulan lalu', '2000-01-02 10:00:00')"
        )
        conn.execute(
            "INSERT INTO tasks (id, user_id, task_text, created_at) "
            "VALUES (12, 10, 'Task aktif A', datetime('now'))"
        )

    result = db_migrate_monthly_task_ids(db_path)

    assert result == {"archived": 1, "renumbered": 1}
    active_tasks = db_list_tasks(10, db_path=db_path)
    assert len(active_tasks) == 1
    assert active_tasks[0]["id"] == 1
    assert active_tasks[0]["task_text"] == "Task aktif A"
    with sqlite3.connect(db_path) as conn:
        archived = conn.execute("SELECT original_id, task_text FROM tasks_archive").fetchone()
    assert archived == (7, "Task bulan lalu")
    assert db_add_task_once(10, "Task baru", 987659, db_path) == 2
    assert db_migrate_monthly_task_ids(db_path) == {"archived": 0, "renumbered": 0}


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


def test_all_archive_includes_active_and_archived_tasks_for_user_in_reverse_period_order(
    tmp_path,
):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO tasks_archive "
            "(original_id, user_id, task_text, status, created_at) "
            "VALUES (?, ?, ?, 'done', ?)",
            [
                (1, 10, "Arsip Feb 2025", "2025-02-05 10:00:00"),
                (2, 10, "Arsip Nov 2026", "2026-11-05 10:00:00"),
                (3, 20, "Task user lain", "2027-01-05 10:00:00"),
            ],
        )
        conn.execute(
            "INSERT INTO tasks (user_id, task_text, status, created_at) "
            "VALUES (10, 'Aktif Jan 2027', 'pending', '2027-01-02 10:00:00')"
        )

    tasks = db_list_all_archive(10, db_path)

    assert [task["task_text"] for task in tasks] == [
        "Aktif Jan 2027",
        "Arsip Nov 2026",
        "Arsip Feb 2025",
    ]
    assert all("user_id" not in task or task["user_id"] == 10 for task in tasks)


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


def test_task_stats_count_active_and_archived_by_status_and_user(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    pending_id = db_add_task(10, "Pending", db_path)
    done_id = db_add_task(10, "Done", db_path)
    assert db_done_task(10, done_id, db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO tasks_archive (original_id, user_id, task_text, status, created_at) "
            "VALUES (?, ?, ?, ?, '2025-01-01 10:00:00')",
            [
                (pending_id, 10, "Arsip pending", "pending"),
                (done_id, 10, "Arsip done", "done"),
                (3, 20, "User lain", "done"),
            ],
        )

    assert db_get_task_stats(10, db_path) == {
        "active_pending": 1,
        "active_done": 1,
        "archive_pending": 1,
        "archive_done": 1,
    }
    assert db_get_task_stats(20, db_path) == {
        "active_pending": 0,
        "active_done": 0,
        "archive_pending": 0,
        "archive_done": 1,
    }


def test_daily_notes_are_scoped_by_user_and_date(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)

    first_id = db_add_daily_note(10, "2026-12-03", "Catatan pertama", db_path)
    second_id = db_add_daily_note(10, "2026-12-03", "Catatan kedua", db_path)
    db_add_daily_note(10, "2026-12-02", "Kemarin", db_path)
    db_add_daily_note(20, "2026-12-03", "User lain", db_path)

    notes = db_list_daily_notes(10, "2026-12-03", db_path)
    assert [note["note_text"] for note in notes] == ["Catatan kedua", "Catatan pertama"]
    assert [note["id"] for note in notes] == [second_id, first_id]
    assert db_list_daily_notes(20, "2026-12-03", db_path)[0]["note_text"] == "User lain"


def test_monthly_recap_data_combines_created_and_completed_tasks_and_scopes_user(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    pending_id = db_add_task(10, "Task belum selesai", db_path)
    done_id = db_add_task(10, "Task dibuat dan selesai", db_path)
    earlier_done_id = db_add_task(10, "Task lama selesai bulan ini", db_path)
    other_user_id = db_add_task(20, "Data privat user lain", db_path)
    with db_connect(db_path) as conn:
        conn.executemany(
            "UPDATE tasks SET created_at = ?, status = ?, done_at = ? WHERE id = ?",
            [
                ("2026-03-10 09:00:00", "pending", None, pending_id),
                ("2026-03-11 09:00:00", "done", "2026-03-12 10:00:00", done_id),
                ("2026-02-10 09:00:00", "done", "2026-03-13 10:00:00", earlier_done_id),
                ("2026-03-14 09:00:00", "done", "2026-03-15 10:00:00", other_user_id),
            ],
        )
    db_add_daily_note(10, "2026-03-12", "Cerita bulan ini", db_path)
    db_add_daily_note(20, "2026-03-12", "Story privat user lain", db_path)

    result = db_get_monthly_recap_data(
        10,
        "2026-02-28 17:00:00",
        "2026-03-31 17:00:00",
        "2026-03-01",
        "2026-04-01",
        db_path,
    )

    assert [task["task_text"] for task in result["tasks"]] == [
        "Task lama selesai bulan ini",
        "Task belum selesai",
        "Task dibuat dan selesai",
    ]
    assert result["stats"] == {
        "tasks_created": 2,
        "tasks_pending": 1,
        "tasks_created_and_done": 1,
        "tasks_completed": 2,
        "stories_count": 1,
    }
    assert [story["note_text"] for story in result["stories"]] == ["Cerita bulan ini"]


def test_monthly_recap_service_uses_local_month_boundaries(monkeypatch, tmp_path):
    captured = {}

    def fake_monthly_recap_data(*args):
        captured["args"] = args
        return {"tasks": [], "stories": [], "stats": {}}

    monkeypatch.setattr(task_service_module, "TZ", "Asia/Jakarta")
    monkeypatch.setattr(task_service_module, "db_get_monthly_recap_data", fake_monthly_recap_data)
    db_path = tmp_path / "todo.db"

    TaskService(db_path).monthly_recap_data(42, "2026-03", date(2026, 3, 3))

    assert captured["args"] == (
        42,
        "2026-02-28 17:00:00",
        "2026-03-03 17:00:00",
        "2026-03-01",
        "2026-03-04",
        db_path,
    )


def test_daily_note_edit_and_delete_enforce_ownership(tmp_path):
    db_path = tmp_path / "todo.db"
    db_init_database(db_path)
    note_id = db_add_daily_note(10, "2026-12-03", "Catatan awal", db_path)

    assert not db_edit_daily_note(20, note_id, "Diubah user lain", db_path)
    assert db_edit_daily_note(10, note_id, "Catatan diperbarui", db_path)
    assert db_list_daily_notes(10, "2026-12-03", db_path)[0]["note_text"] == "Catatan diperbarui"
    assert not db_delete_daily_note(20, note_id, db_path)
    assert db_delete_daily_note(10, note_id, db_path)
    assert db_list_daily_notes(10, "2026-12-03", db_path) == []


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
