"""Akses SQLite untuk task dan arsip."""

import sqlite3
from pathlib import Path
from typing import Any

from config import DB_PATH

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    task_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'done')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    done_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks_archive (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    task_text TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    done_at TEXT,
    archived_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_status
    ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_created
    ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_archive_month
    ON tasks_archive(substr(created_at, 1, 7));
"""


def db_init_database(db_path: Path | str = DB_PATH) -> None:
    """Buat database beserta tabel dan index."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)


def db_connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Buka koneksi SQLite dengan pengaturan aman."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def db_add_task(user_id: int, task_text: str, db_path: Path | str = DB_PATH) -> int:
    """Tambah task pending untuk user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO tasks (user_id, task_text, status) VALUES (?, ?, 'pending')",
            (user_id, task_text),
        )
        return int(cursor.lastrowid)


def db_list_tasks(
    user_id: int, month: str | None = None, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil task aktif milik user, opsional dibatasi bulan."""
    if month:
        sql = "SELECT * FROM tasks WHERE user_id = ? AND substr(created_at, 1, 7) = ? ORDER BY id"
        params: tuple[Any, ...] = (user_id, month)
    else:
        sql = "SELECT * FROM tasks WHERE user_id = ? ORDER BY id"
        params = (user_id,)
    with db_connect(db_path) as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def db_done_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Tandai task milik user sebagai selesai."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE tasks SET status = 'done', done_at = datetime('now') "
            "WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        )
        return cursor.rowcount > 0


def db_delete_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Hapus task milik user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
        return cursor.rowcount > 0


def db_get_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Ambil satu task milik user."""
    with db_connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
        ).fetchone()
        return dict(row) if row else None


def db_list_archive(
    user_id: int, month: str, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil arsip user pada bulan tertentu."""
    with db_connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM tasks_archive WHERE user_id = ? "
            "AND substr(created_at, 1, 7) = ? ORDER BY id",
            (user_id, month),
        ).fetchall()
        return [dict(row) for row in rows]


def db_archive_old_tasks(db_path: Path | str = DB_PATH) -> int:
    """Arsipkan task bulan lama dalam satu transaksi."""
    with db_connect(db_path) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO tasks_archive
                    (original_id, user_id, task_text, status, created_at, done_at, archived_at)
                SELECT id, user_id, task_text, status, created_at, done_at, datetime('now')
                FROM tasks
                WHERE strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')
                """
            )
            cursor = conn.execute(
                """
                DELETE FROM tasks
                WHERE strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')
                """
            )
            return cursor.rowcount
