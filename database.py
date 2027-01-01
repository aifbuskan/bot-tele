"""Akses SQLite untuk task dan arsip."""

# sqlite3 menjadi satu-satunya modul yang mengelola koneksi dan SQL proyek.
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Iterator
from zoneinfo import ZoneInfo

# Lokasi database bawaan dibaca dari konfigurasi aplikasi.
from config import DB_PATH, TZ
from telemetry import log_timing

SQLITE_BUSY_TIMEOUT_MS = 5000

# SCHEMA adalah definisi idempoten untuk tabel task, arsip, dan index pencarian.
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

CREATE TABLE IF NOT EXISTS task_id_period (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    month TEXT NOT NULL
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
    # Ubah input menjadi Path agar menerima string maupun objek Path.
    path = Path(db_path)
    # Pastikan direktori penyimpanan tersedia sebelum koneksi dibuat.
    path.parent.mkdir(parents=True, exist_ok=True)
    # executescript menjalankan seluruh skema sekaligus dan aman diulang.
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)
        with conn:
            db_migrate_processed_updates(conn)
            db_migrate_task_id_period(conn)
            db_migrate_daily_notes(conn)
            db_migrate_task_due_dates(conn)
            db_migrate_performance_indexes(conn)


def db_migrate_processed_updates(conn: sqlite3.Connection) -> None:
    """Tambahkan ledger update secara additive dan idempoten."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS processed_updates ("
        "update_id INTEGER PRIMARY KEY, "
        "processed_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


def db_migrate_task_id_period(conn: sqlite3.Connection) -> None:
    """Tambahkan metadata periode ID task secara additive dan idempoten."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS task_id_period ("
        "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
        "month TEXT NOT NULL)"
    )


def db_migrate_daily_notes(conn: sqlite3.Connection) -> None:
    """Tambahkan tabel catatan harian secara additive dan idempoten."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS daily_notes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "user_id INTEGER NOT NULL, "
        "note_date TEXT NOT NULL, "
        "note_text TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_daily_notes_user_date ON daily_notes(user_id, note_date)"
    )


def db_migrate_task_due_dates(conn: sqlite3.Connection) -> None:
    """Tambahkan kolom tenggat ke task aktif dan arsip tanpa mengubah data lama."""
    for table_name in ("tasks", "tasks_archive"):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}
        if "due_date" not in columns:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN due_date TEXT")


def db_migrate_performance_indexes(conn: sqlite3.Connection) -> None:
    """Add query and retention indexes without modifying existing data."""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_created ON tasks(user_id, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_due ON tasks(user_id, due_date)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_archive_user_archived "
        "ON tasks_archive(user_id, archived_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_archive_user_original "
        "ON tasks_archive(user_id, original_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_processed_updates_processed "
        "ON processed_updates(processed_at)"
    )


@contextmanager
def db_connect(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Buka koneksi SQLite dan pastikan transaksi serta koneksi ditutup."""
    # Normalisasi lokasi file dan buat folder induknya jika belum ada.
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Setiap operasi menggunakan koneksi baru, tidak ada koneksi global.
    started = perf_counter()
    log_timing("db_start")
    open_started = perf_counter()
    try:
        conn = sqlite3.connect(path, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    except sqlite3.Error as exc:
        log_timing(
            "db_connection_open_failed",
            (perf_counter() - open_started) * 1000,
            error_type=type(exc).__name__,
        )
        raise
    log_timing("db_connection_opened", (perf_counter() - open_started) * 1000)
    try:
        # Row hasil query dapat diubah menjadi dict melalui sqlite3.Row.
        conn.row_factory = sqlite3.Row
        # Aktifkan integritas foreign key pada koneksi ini.
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous = NORMAL")
        # Context koneksi commit saat sukses dan rollback bila terjadi exception.
        with conn:
            yield conn
    finally:
        close_started = perf_counter()
        try:
            conn.close()
        finally:
            log_timing(
                "db_connection_closed",
                (perf_counter() - close_started) * 1000,
            )
            log_timing("db_end", (perf_counter() - started) * 1000)


def db_add_task(
    user_id: int,
    task_text: str,
    db_path: Path | str = DB_PATH,
    due_date: str | None = None,
) -> int:
    """Tambah task pending untuk user."""
    # Context manager menutup koneksi dan melakukan commit/rollback SQL write.
    with db_connect(db_path) as conn:
        _db_ensure_monthly_task_ids(conn)
        # Parameter pengganti mencegah SQL injection dari task_text.
        cursor = conn.execute(
            "INSERT INTO tasks (user_id, task_text, status, due_date) VALUES (?, ?, 'pending', ?)",
            (user_id, task_text, due_date),
        )
        # lastrowid mengembalikan ID baris baru agar dapat ditampilkan ke user.
        return int(cursor.lastrowid)


def db_add_tasks(
    user_id: int,
    task_texts: list[str],
    due_date: str | None = None,
    db_path: Path | str = DB_PATH,
) -> list[int]:
    """Tambah beberapa task user dalam satu transaksi."""
    with db_connect(db_path) as conn:
        _db_ensure_monthly_task_ids(conn)
        task_ids = []
        for task_text in task_texts:
            cursor = conn.execute(
                "INSERT INTO tasks (user_id, task_text, status, due_date) "
                "VALUES (?, ?, 'pending', ?)",
                (user_id, task_text, due_date),
            )
            task_ids.append(int(cursor.lastrowid))
        return task_ids


def db_add_task_once(
    user_id: int, task_text: str, telegram_update_id: int, db_path: Path | str = DB_PATH
) -> int | None:
    """Tambah task sekali saja untuk satu Telegram update."""
    task_ids = db_add_tasks_once(user_id, [task_text], telegram_update_id, db_path)
    return task_ids[0] if task_ids else None


def db_add_tasks_once(
    user_id: int,
    task_texts: list[str],
    telegram_update_id: int,
    db_path: Path | str = DB_PATH,
    due_date: str | None = None,
) -> list[int] | None:
    """Tambah beberapa task sekali saja untuk satu Telegram update."""
    with db_connect(db_path) as conn:
        receipt = conn.execute(
            "INSERT INTO processed_updates (update_id) VALUES (?) "
            "ON CONFLICT(update_id) DO NOTHING",
            (telegram_update_id,),
        )
        if not receipt.rowcount:
            return None
        _db_ensure_monthly_task_ids(conn)
        task_ids = []
        for task_text in task_texts:
            cursor = conn.execute(
                "INSERT INTO tasks (user_id, task_text, status, due_date) "
                "VALUES (?, ?, 'pending', ?)",
                (user_id, task_text, due_date),
            )
            task_ids.append(int(cursor.lastrowid))
        return task_ids


def db_list_tasks(
    user_id: int, month: str | None = None, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil task aktif milik user, opsional dibatasi bulan."""
    # Bila bulan diberikan, tambahkan filter YYYY-MM pada created_at.
    if month:
        sql = "SELECT * FROM tasks WHERE user_id = ? AND substr(created_at, 1, 7) = ? ORDER BY id"
        params: tuple[Any, ...] = (user_id, month)
    else:
        # Tanpa filter bulan, hanya task milik user yang dikembalikan.
        sql = "SELECT * FROM tasks WHERE user_id = ? ORDER BY id"
        params = (user_id,)
    with db_connect(db_path) as conn:
        _db_rollover_month(conn)
        # Konversi setiap sqlite3.Row menjadi dict agar mudah dipakai handler.
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def db_list_pending_tasks(user_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    """Ambil task aktif berstatus pending milik user."""
    sql = "SELECT * FROM tasks WHERE user_id = ? AND status = 'pending' ORDER BY id"
    with db_connect(db_path) as conn:
        _db_rollover_month(conn)
        return [dict(row) for row in conn.execute(sql, (user_id,)).fetchall()]


def db_list_done_tasks(user_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    """Ambil semua task selesai milik user, termasuk task yang sudah diarsipkan."""
    sql = """
        SELECT id, task_text, status, created_at, done_at, 'active' AS source
        FROM tasks
        WHERE user_id = ? AND status = 'done'
        UNION ALL
        SELECT original_id AS id, task_text, status, created_at, done_at, 'archive' AS source
        FROM tasks_archive
        WHERE user_id = ? AND status = 'done'
        ORDER BY created_at, id
    """
    with db_connect(db_path) as conn:
        _db_rollover_month(conn)
        return [dict(row) for row in conn.execute(sql, (user_id, user_id)).fetchall()]


def db_done_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Tandai task milik user sebagai selesai."""
    with db_connect(db_path) as conn:
        # Filter id dan user_id memastikan hanya pemilik yang dapat mengubah task.
        cursor = conn.execute(
            "UPDATE tasks SET status = 'done', "
            "done_at = CASE WHEN status = 'done' THEN COALESCE(done_at, datetime('now')) "
            "ELSE datetime('now') END "
            "WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        )
        # rowcount menunjukkan apakah tepat satu baris berhasil diperbarui.
        return cursor.rowcount > 0


def db_done_tasks(
    user_id: int, task_ids: list[int], db_path: Path | str = DB_PATH
) -> dict[str, list[int]]:
    """Tandai beberapa task milik user sebagai selesai dalam satu transaksi."""
    unique_ids = list(dict.fromkeys(task_ids))
    if not unique_ids:
        return {"done": [], "not_found": []}

    placeholders = ",".join("?" for _ in unique_ids)
    params: tuple[Any, ...] = (user_id, *unique_ids)
    with db_connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT id FROM tasks WHERE user_id = ? AND id IN ({placeholders})",
            params,
        ).fetchall()
        found_ids = [int(row["id"]) for row in rows]
        if found_ids:
            found_placeholders = ",".join("?" for _ in found_ids)
            conn.execute(
                "UPDATE tasks SET status = 'done', "
                "done_at = CASE WHEN status = 'done' THEN COALESCE(done_at, datetime('now')) "
                "ELSE datetime('now') END "
                f"WHERE user_id = ? AND id IN ({found_placeholders})",
                (user_id, *found_ids),
            )

    return {
        "done": [task_id for task_id in unique_ids if task_id in found_ids],
        "not_found": [task_id for task_id in unique_ids if task_id not in found_ids],
    }


def db_set_task_status(
    user_id: int, task_id: int, status: str, db_path: Path | str = DB_PATH
) -> bool:
    """Set status for an owned task and keep done_at consistent."""
    if status not in {"pending", "done"}:
        raise ValueError("Invalid task status")
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE tasks SET status = ?, "
            "done_at = CASE WHEN ? = 'done' THEN datetime('now') ELSE NULL END "
            "WHERE id = ? AND user_id = ?",
            (status, status, task_id, user_id),
        )
        return cursor.rowcount > 0


def db_edit_task(user_id: int, task_id: int, task_text: str, db_path: Path | str = DB_PATH) -> bool:
    """Ubah teks task aktif hanya jika task dimiliki user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE tasks SET task_text = ? WHERE id = ? AND user_id = ?",
            (task_text, task_id, user_id),
        )
        return cursor.rowcount > 0


def db_update_task(
    user_id: int,
    task_id: int,
    task_text: str | None = None,
    status: str | None = None,
    due_date: str | None = None,
    update_due_date: bool = False,
    db_path: Path | str = DB_PATH,
) -> bool:
    """Update selected fields on a task owned by the user."""
    assignments = []
    values: list[Any] = []
    if task_text is not None:
        assignments.append("task_text = ?")
        values.append(task_text)
    if status is not None:
        if status not in {"pending", "done"}:
            raise ValueError("Invalid task status")
        assignments.extend(
            [
                "status = ?",
                "done_at = CASE WHEN ? = 'done' THEN COALESCE(done_at, "
                "datetime('now')) ELSE NULL END",
            ]
        )
        values.extend([status, status])
    if update_due_date:
        assignments.append("due_date = ?")
        values.append(due_date)
    if not assignments:
        return False
    values.extend([task_id, user_id])
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ? AND user_id = ?",
            values,
        )
        return cursor.rowcount > 0


def db_get_task_stats(user_id: int, db_path: Path | str = DB_PATH) -> dict[str, int]:
    """Hitung task pending dan selesai yang aktif maupun diarsipkan."""
    sql = """
        SELECT
            (SELECT COUNT(*) FROM tasks WHERE user_id = ? AND status = 'pending')
                AS active_pending,
            (SELECT COUNT(*) FROM tasks WHERE user_id = ? AND status = 'done')
                AS active_done,
            (SELECT COUNT(*) FROM tasks_archive WHERE user_id = ? AND status = 'pending')
                AS archive_pending,
            (SELECT COUNT(*) FROM tasks_archive WHERE user_id = ? AND status = 'done')
                AS archive_done
    """
    with db_connect(db_path) as conn:
        _db_rollover_month(conn)
        row = conn.execute(sql, (user_id, user_id, user_id, user_id)).fetchone()
        return {key: int(row[key]) for key in row.keys()}


def db_prune_processed_updates(retention_days: int = 90, db_path: Path | str = DB_PATH) -> int:
    """Remove old /add deduplication receipts after Telegram retry windows expire."""
    if retention_days < 1:
        raise ValueError("retention_days must be positive")
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM processed_updates WHERE processed_at < datetime('now', ?)",
            (f"-{retention_days} days",),
        )
        return cursor.rowcount


def db_backup_database(db_path: Path | str = DB_PATH) -> dict[str, int | str]:
    """Create or replace one consistent, bounded-size SQLite recovery backup."""
    source_path = Path(db_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Database tidak ditemukan: {source_path}")
    backup_path = source_path.with_name(f"{source_path.name}.backup")
    temporary_path = source_path.with_name(f"{source_path.name}.backup.tmp")
    started = perf_counter()
    try:
        with (
            closing(sqlite3.connect(source_path, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)) as source,
            closing(sqlite3.connect(temporary_path)) as backup,
        ):
            source.backup(backup)
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, backup_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    size_bytes = backup_path.stat().st_size
    log_timing(
        "db_backup_complete",
        (perf_counter() - started) * 1000,
        backup_bytes=size_bytes,
    )
    return {"file": backup_path.name, "size_bytes": size_bytes}


def db_get_operational_metrics(db_path: Path | str = DB_PATH) -> dict[str, int]:
    """Return privacy-safe database sizes and operational row counts."""
    path = Path(db_path)
    wal_path = Path(f"{path}-wal")
    if not path.exists():
        return {
            "database_bytes": 0,
            "wal_bytes": 0,
            "processed_updates": 0,
            "active_tasks": 0,
            "archived_tasks": 0,
        }
    with db_connect(path) as conn:
        row = conn.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM processed_updates) AS processed_updates, "
            "(SELECT COUNT(*) FROM tasks) AS active_tasks, "
            "(SELECT COUNT(*) FROM tasks_archive) AS archived_tasks"
        ).fetchone()
    return {
        "database_bytes": path.stat().st_size,
        "wal_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
        "processed_updates": int(row["processed_updates"]),
        "active_tasks": int(row["active_tasks"]),
        "archived_tasks": int(row["archived_tasks"]),
    }


def db_add_daily_note(
    user_id: int, note_date: str, note_text: str, db_path: Path | str = DB_PATH
) -> int:
    """Simpan catatan harian untuk user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO daily_notes (user_id, note_date, note_text) VALUES (?, ?, ?)",
            (user_id, note_date, note_text),
        )
        return int(cursor.lastrowid)


def db_list_daily_notes(
    user_id: int, note_date: str, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil catatan tanggal tertentu milik user, dari yang terbaru."""
    with db_connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, note_date, note_text, created_at FROM daily_notes "
            "WHERE user_id = ? AND note_date = ? ORDER BY id DESC",
            (user_id, note_date),
        ).fetchall()
        return [dict(row) for row in rows]


def db_edit_daily_note(
    user_id: int, note_id: int, note_text: str, db_path: Path | str = DB_PATH
) -> bool:
    """Ubah isi catatan hanya jika catatan dimiliki user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE daily_notes SET note_text = ? WHERE id = ? AND user_id = ?",
            (note_text, note_id, user_id),
        )
        return cursor.rowcount > 0


def db_delete_daily_note(user_id: int, note_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Hapus catatan hanya jika catatan dimiliki user."""
    with db_connect(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM daily_notes WHERE id = ? AND user_id = ?",
            (note_id, user_id),
        )
        return cursor.rowcount > 0


def db_add_story(
    user_id: int, story_date: str, story_text: str, db_path: Path | str = DB_PATH
) -> int:
    """Simpan story di penyimpanan catatan yang kompatibel."""
    return db_add_daily_note(user_id, story_date, story_text, db_path)


def db_list_stories(
    user_id: int, story_date: str, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil story milik user, termasuk catatan lama, pada tanggal tertentu."""
    return db_list_daily_notes(user_id, story_date, db_path)


def db_list_stories_period(
    user_id: int,
    start_date: str,
    end_date: str,
    db_path: Path | str = DB_PATH,
) -> list[dict[str, Any]]:
    """Ambil seluruh story milik user dalam rentang tanggal [start, end)."""
    with db_connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, note_date, note_text, created_at FROM daily_notes "
            "WHERE user_id = ? AND note_date >= ? AND note_date < ? "
            "ORDER BY note_date, id",
            (user_id, start_date, end_date),
        ).fetchall()
        return [dict(row) for row in rows]


def db_edit_story(
    user_id: int, story_id: int, story_text: str, db_path: Path | str = DB_PATH
) -> bool:
    """Ubah story hanya jika story dimiliki user."""
    return db_edit_daily_note(user_id, story_id, story_text, db_path)


def db_delete_story(user_id: int, story_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Hapus story hanya jika story dimiliki user."""
    return db_delete_daily_note(user_id, story_id, db_path)


def db_delete_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Hapus task milik user dan rapatkan kembali ID task aktif."""
    with db_connect(db_path) as conn:
        # Hapus hanya jika id dan kepemilikan user cocok.
        cursor = conn.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
        if not cursor.rowcount:
            return False
        _db_renumber_active_task_ids(conn)
        return True


def db_get_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Ambil satu task milik user."""
    with db_connect(db_path) as conn:
        # Ambil baris tunggal dengan filter kepemilikan.
        row = conn.execute(
            "SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
        ).fetchone()
        # Kembalikan dict atau None bila task tidak ditemukan.
        return dict(row) if row else None


def db_list_archive(
    user_id: int, month: str, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil task arsip dan task aktif historis user pada bulan tertentu."""
    sql = """
        SELECT id, id AS original_id, user_id, task_text, status, created_at, done_at, due_date,
               'active' AS source
        FROM tasks
        WHERE user_id = ? AND substr(created_at, 1, 7) = ?
        UNION ALL
        SELECT id, original_id, user_id, task_text, status, created_at, done_at, due_date,
               'archive' AS source
        FROM tasks_archive
        WHERE user_id = ? AND substr(created_at, 1, 7) = ?
        ORDER BY created_at, id
    """
    with db_connect(db_path) as conn:
        rows = conn.execute(sql, (user_id, month, user_id, month)).fetchall()
        return [dict(row) for row in rows]


def db_get_monthly_recap_data(
    user_id: int,
    start_utc: str,
    end_utc: str,
    story_start: str,
    story_end: str,
    db_path: Path | str = DB_PATH,
) -> dict[str, Any]:
    """Return one user's task activity and stories for a local calendar period."""
    task_rows_sql = """
        WITH all_tasks AS (
            SELECT id, user_id, task_text, status, created_at, done_at, due_date,
                   'active' AS source
            FROM tasks
            WHERE user_id = ?
            UNION ALL
            SELECT original_id AS id, user_id, task_text, status, created_at, done_at, due_date,
                   'archive' AS source
            FROM tasks_archive
            WHERE user_id = ?
        )
        SELECT id, task_text, status, created_at, done_at, due_date, source,
               (created_at >= ? AND created_at < ?) AS created_in_month,
               (done_at >= ? AND done_at < ?) AS completed_in_month
        FROM all_tasks
        WHERE (created_at >= ? AND created_at < ?)
           OR (status = 'done' AND done_at >= ? AND done_at < ?)
        ORDER BY created_at, id
    """
    stats_sql = """
        WITH all_tasks AS (
            SELECT user_id, status, created_at, done_at FROM tasks WHERE user_id = ?
            UNION ALL
            SELECT user_id, status, created_at, done_at
            FROM tasks_archive WHERE user_id = ?
        )
        SELECT
            SUM(CASE WHEN created_at >= ? AND created_at < ?
                     THEN 1 ELSE 0 END) AS created_count,
            SUM(CASE WHEN created_at >= ? AND created_at < ? AND status = 'pending'
                     THEN 1 ELSE 0 END) AS pending_count,
            SUM(CASE WHEN created_at >= ? AND created_at < ? AND status = 'done'
                     THEN 1 ELSE 0 END) AS created_done_count,
            SUM(CASE WHEN status = 'done' AND done_at >= ? AND done_at < ?
                     THEN 1 ELSE 0 END) AS completed_count
        FROM all_tasks
    """
    task_period = (start_utc, end_utc)
    with db_connect(db_path) as conn:
        conn.execute("BEGIN")
        tasks = conn.execute(
            task_rows_sql,
            (user_id, user_id, *task_period, *task_period, *task_period, *task_period),
        ).fetchall()
        stats = conn.execute(
            stats_sql,
            (user_id, user_id, *task_period, *task_period, *task_period, *task_period),
        ).fetchone()
        stories = conn.execute(
            "SELECT id, note_date, note_text, created_at FROM daily_notes "
            "WHERE user_id = ? AND note_date >= ? AND note_date < ? "
            "ORDER BY note_date, id",
            (user_id, story_start, story_end),
        ).fetchall()
    return {
        "tasks": [dict(row) for row in tasks],
        "stories": [dict(row) for row in stories],
        "stats": {
            "tasks_created": int(stats["created_count"] or 0),
            "tasks_pending": int(stats["pending_count"] or 0),
            "tasks_created_and_done": int(stats["created_done_count"] or 0),
            "tasks_completed": int(stats["completed_count"] or 0),
            "stories_count": len(stories),
        },
    }


def db_list_archive_year(
    user_id: int, year: int, db_path: Path | str = DB_PATH
) -> list[dict[str, Any]]:
    """Ambil task arsip dan task aktif historis user pada tahun tertentu."""
    year_prefix = f"{year:04d}"
    sql = """
        SELECT id, id AS original_id, user_id, task_text, status, created_at, done_at, due_date,
               'active' AS source
        FROM tasks
        WHERE user_id = ? AND substr(created_at, 1, 4) = ?
        UNION ALL
        SELECT id, original_id, user_id, task_text, status, created_at, done_at, due_date,
               'archive' AS source
        FROM tasks_archive
        WHERE user_id = ? AND substr(created_at, 1, 4) = ?
        ORDER BY created_at, id
    """
    with db_connect(db_path) as conn:
        rows = conn.execute(sql, (user_id, year_prefix, user_id, year_prefix)).fetchall()
        return [dict(row) for row in rows]


def db_list_all_archive(user_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    """Ambil semua task aktif dan arsip milik user, terbaru lebih dulu."""
    sql = """
        SELECT *
        FROM (
            SELECT id AS original_id, user_id, task_text, status, created_at, done_at, due_date
            FROM tasks
            WHERE user_id = ?
            UNION ALL
            SELECT original_id, user_id, task_text, status, created_at, done_at, due_date
            FROM tasks_archive
            WHERE user_id = ?
        )
        ORDER BY substr(created_at, 1, 7) DESC, created_at DESC, original_id DESC
    """
    with db_connect(db_path) as conn:
        rows = conn.execute(sql, (user_id, user_id)).fetchall()
        return [dict(row) for row in rows]


def db_archive_old_tasks(db_path: Path | str = DB_PATH) -> int:
    """Arsipkan task bulan lama dalam satu transaksi."""
    with db_connect(db_path) as conn:
        with conn:
            return _db_rollover_month(conn)[0]


def db_migrate_monthly_task_ids(db_path: Path | str = DB_PATH) -> dict[str, int]:
    """Arsipkan task lama dan mulai ulang ID task aktif dari satu."""
    with db_connect(db_path) as conn:
        with conn:
            db_migrate_task_id_period(conn)
            archived_count = _db_archive_old_tasks(conn)
            renumbered_count = _db_renumber_active_task_ids(conn)
            conn.execute(
                "INSERT INTO task_id_period (singleton, month) VALUES (1, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET month = excluded.month",
                (_db_local_current_month(),),
            )
            return {"archived": archived_count, "renumbered": renumbered_count}


def _db_ensure_monthly_task_ids(conn: sqlite3.Connection) -> int:
    """Archive and renumber tasks once when the local calendar month changes."""
    db_migrate_task_id_period(conn)
    current_month = _db_local_current_month()
    previous_period = conn.execute(
        "SELECT month FROM task_id_period WHERE singleton = 1"
    ).fetchone()
    if previous_period is not None and previous_period[0] == current_month:
        return 0

    archived_count, _ = _db_rollover_month(conn)
    return archived_count


def _db_local_current_month() -> str:
    """Dapatkan periode YYYY-MM pada zona waktu aplikasi."""
    return datetime.now(ZoneInfo(TZ)).strftime("%Y-%m")


def _db_created_month(created_at: str) -> str:
    """Konversi waktu pembuatan UTC ke periode lokal aplikasi."""
    created = datetime.strptime(created_at[:19], "%Y-%m-%d %H:%M:%S")
    created = created.replace(tzinfo=timezone.utc)
    return created.astimezone(ZoneInfo(TZ)).strftime("%Y-%m")


def _db_rollover_month(conn: sqlite3.Connection) -> tuple[int, int]:
    """Arsipkan semua task lama dan rapikan ID aktif untuk bulan berjalan."""
    db_migrate_task_id_period(conn)
    archived_count = _db_archive_old_tasks(conn)
    renumbered_count = _db_renumber_active_task_ids(conn)
    current_month = _db_local_current_month()
    conn.execute(
        "INSERT INTO task_id_period (singleton, month) VALUES (1, ?) "
        "ON CONFLICT(singleton) DO UPDATE SET month = excluded.month",
        (current_month,),
    )
    return archived_count, renumbered_count


def _db_archive_old_tasks(conn: sqlite3.Connection) -> int:
    """Pindahkan task sebelum bulan lokal ini ke arsip dalam transaksi pemanggil."""
    current_month = _db_local_current_month()
    old_tasks = conn.execute(
        "SELECT id, user_id, task_text, status, created_at, done_at, due_date FROM tasks"
    ).fetchall()
    old_ids = [
        int(row["id"])
        for row in old_tasks
        if _db_created_month(str(row["created_at"])) < current_month
    ]
    if not old_ids:
        return 0

    placeholders = ",".join("?" for _ in old_ids)
    old_task_rows = conn.execute(
        "SELECT id, user_id, task_text, status, created_at, done_at, due_date "
        f"FROM tasks WHERE id IN ({placeholders})",
        tuple(old_ids),
    ).fetchall()
    conn.executemany(
        "INSERT INTO tasks_archive "
        "(original_id, user_id, task_text, status, created_at, done_at, archived_at, due_date) "
        "VALUES (?, ?, ?, ?, ?, ?, datetime('now'), ?)",
        [
            (
                int(row["id"]),
                int(row["user_id"]),
                row["task_text"],
                row["status"],
                row["created_at"],
                row["done_at"],
                row["due_date"],
            )
            for row in old_task_rows
        ],
    )
    cursor = conn.execute(f"DELETE FROM tasks WHERE id IN ({placeholders})", tuple(old_ids))
    return cursor.rowcount


def _db_renumber_active_task_ids(conn: sqlite3.Connection) -> int:
    """Renumber remaining active tasks from one and reset AUTOINCREMENT."""
    rows = conn.execute("SELECT id FROM tasks ORDER BY created_at, id").fetchall()
    original_ids = [int(row[0]) for row in rows]
    new_ids = list(range(1, len(original_ids) + 1))
    changed_count = sum(old_id != new_id for old_id, new_id in zip(original_ids, new_ids))

    if changed_count:
        temporary_start = max(original_ids, default=0) + len(original_ids) + 1
        for offset, old_id in enumerate(original_ids):
            conn.execute(
                "UPDATE tasks SET id = ? WHERE id = ?",
                (temporary_start + offset, old_id),
            )
        for offset, temporary_id in enumerate(
            range(temporary_start, temporary_start + len(original_ids)), start=1
        ):
            conn.execute("UPDATE tasks SET id = ? WHERE id = ?", (offset, temporary_id))

    conn.execute("DELETE FROM sqlite_sequence WHERE name = 'tasks'")
    if new_ids:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('tasks', ?)", (new_ids[-1],))
    return changed_count
