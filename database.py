"""Akses SQLite untuk task dan arsip."""

# sqlite3 menjadi satu-satunya modul yang mengelola koneksi dan SQL proyek.
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator

# Lokasi database bawaan dibaca dari konfigurasi aplikasi.
from config import DB_PATH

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


@contextmanager
def db_connect(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Buka koneksi SQLite dan pastikan transaksi serta koneksi ditutup."""
    # Normalisasi lokasi file dan buat folder induknya jika belum ada.
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Setiap operasi menggunakan koneksi baru, tidak ada koneksi global.
    conn = sqlite3.connect(path)
    try:
        # Row hasil query dapat diubah menjadi dict melalui sqlite3.Row.
        conn.row_factory = sqlite3.Row
        # Aktifkan integritas foreign key pada koneksi ini.
        conn.execute("PRAGMA foreign_keys = ON")
        # Aktifkan WAL untuk mengurangi konflik baca/tulis pada WSGI.
        conn.execute("PRAGMA journal_mode = WAL")
        # Context koneksi commit saat sukses dan rollback bila terjadi exception.
        with conn:
            yield conn
    finally:
        conn.close()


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
        # Konversi setiap sqlite3.Row menjadi dict agar mudah dipakai handler.
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def db_list_pending_tasks(user_id: int, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    """Ambil task aktif berstatus pending milik user."""
    sql = "SELECT * FROM tasks WHERE user_id = ? AND status = 'pending' ORDER BY id"
    with db_connect(db_path) as conn:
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
        return [dict(row) for row in conn.execute(sql, (user_id, user_id)).fetchall()]


def db_done_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Tandai task milik user sebagai selesai."""
    with db_connect(db_path) as conn:
        # Filter id dan user_id memastikan hanya pemilik yang dapat mengubah task.
        cursor = conn.execute(
            "UPDATE tasks SET status = 'done', done_at = datetime('now') "
            "WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        )
        # rowcount menunjukkan apakah tepat satu baris berhasil diperbarui.
        return cursor.rowcount > 0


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
        row = conn.execute(sql, (user_id, user_id, user_id, user_id)).fetchone()
        return {key: int(row[key]) for key in row.keys()}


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


def db_delete_task(user_id: int, task_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Hapus task milik user."""
    with db_connect(db_path) as conn:
        # Hapus hanya jika id dan kepemilikan user cocok.
        cursor = conn.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
        # Nilai True berarti penghapusan berhasil dilakukan.
        return cursor.rowcount > 0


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
            return _db_ensure_monthly_task_ids(conn)


def db_migrate_monthly_task_ids(db_path: Path | str = DB_PATH) -> dict[str, int]:
    """Arsipkan task lama dan mulai ulang ID task aktif dari satu."""
    with db_connect(db_path) as conn:
        with conn:
            db_migrate_task_id_period(conn)
            archived_count = _db_archive_old_tasks(conn)
            renumbered_count = _db_renumber_active_task_ids(conn)
            conn.execute(
                "INSERT INTO task_id_period (singleton, month) "
                "VALUES (1, strftime('%Y-%m', 'now', 'localtime')) "
                "ON CONFLICT(singleton) DO UPDATE SET month = excluded.month"
            )
            return {"archived": archived_count, "renumbered": renumbered_count}


def _db_ensure_monthly_task_ids(conn: sqlite3.Connection) -> int:
    """Archive and renumber tasks once when the local calendar month changes."""
    db_migrate_task_id_period(conn)
    current_month = conn.execute("SELECT strftime('%Y-%m', 'now', 'localtime')").fetchone()[0]
    previous_period = conn.execute(
        "SELECT month FROM task_id_period WHERE singleton = 1"
    ).fetchone()
    if previous_period is not None and previous_period[0] == current_month:
        return 0

    archived_count = _db_archive_old_tasks(conn)
    _db_renumber_active_task_ids(conn)
    conn.execute(
        "INSERT INTO task_id_period (singleton, month) VALUES (1, ?) "
        "ON CONFLICT(singleton) DO UPDATE SET month = excluded.month",
        (current_month,),
    )
    return archived_count


def _db_archive_old_tasks(conn: sqlite3.Connection) -> int:
    """Pindahkan task sebelum bulan ini ke arsip dalam transaksi pemanggil."""
    conn.execute(
        """
        INSERT INTO tasks_archive
            (original_id, user_id, task_text, status, created_at, done_at, archived_at, due_date)
        SELECT id, user_id, task_text, status, created_at, done_at, datetime('now'), due_date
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
