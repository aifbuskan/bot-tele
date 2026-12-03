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


def db_migrate_processed_updates(conn: sqlite3.Connection) -> None:
    """Tambahkan ledger update secara additive dan idempoten."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS processed_updates ("
        "update_id INTEGER PRIMARY KEY, "
        "processed_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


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


def db_add_task(user_id: int, task_text: str, db_path: Path | str = DB_PATH) -> int:
    """Tambah task pending untuk user."""
    # Context manager menutup koneksi dan melakukan commit/rollback SQL write.
    with db_connect(db_path) as conn:
        # Parameter pengganti mencegah SQL injection dari task_text.
        cursor = conn.execute(
            "INSERT INTO tasks (user_id, task_text, status) VALUES (?, ?, 'pending')",
            (user_id, task_text),
        )
        # lastrowid mengembalikan ID baris baru agar dapat ditampilkan ke user.
        return int(cursor.lastrowid)


def db_add_task_once(
    user_id: int, task_text: str, telegram_update_id: int, db_path: Path | str = DB_PATH
) -> int | None:
    """Tambah task sekali saja untuk satu Telegram update."""
    with db_connect(db_path) as conn:
        receipt = conn.execute(
            "INSERT INTO processed_updates (update_id) VALUES (?) "
            "ON CONFLICT(update_id) DO NOTHING",
            (telegram_update_id,),
        )
        if not receipt.rowcount:
            return None
        cursor = conn.execute(
            "INSERT INTO tasks (user_id, task_text, status) VALUES (?, ?, 'pending')",
            (user_id, task_text),
        )
        return int(cursor.lastrowid)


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
        SELECT id, id AS original_id, user_id, task_text, status, created_at, done_at,
               'active' AS source
        FROM tasks
        WHERE user_id = ? AND substr(created_at, 1, 7) = ?
        UNION ALL
        SELECT id, original_id, user_id, task_text, status, created_at, done_at,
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
        SELECT id, id AS original_id, user_id, task_text, status, created_at, done_at,
               'active' AS source
        FROM tasks
        WHERE user_id = ? AND substr(created_at, 1, 4) = ?
        UNION ALL
        SELECT id, original_id, user_id, task_text, status, created_at, done_at,
               'archive' AS source
        FROM tasks_archive
        WHERE user_id = ? AND substr(created_at, 1, 4) = ?
        ORDER BY created_at, id
    """
    with db_connect(db_path) as conn:
        rows = conn.execute(sql, (user_id, year_prefix, user_id, year_prefix)).fetchall()
        return [dict(row) for row in rows]


def db_archive_old_tasks(db_path: Path | str = DB_PATH) -> int:
    """Arsipkan task bulan lama dalam satu transaksi."""
    with db_connect(db_path) as conn:
        # Nested with memastikan insert dan delete dalam satu transaksi atomik.
        with conn:
            # Salin task lama beserta metadata ke tabel arsip.
            conn.execute(
                """
                INSERT INTO tasks_archive
                    (original_id, user_id, task_text, status, created_at, done_at, archived_at)
                SELECT id, user_id, task_text, status, created_at, done_at, datetime('now')
                FROM tasks
                WHERE strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')
                """
            )
            # Hapus hanya baris lama yang justru telah disalin ke arsip.
            cursor = conn.execute(
                """
                DELETE FROM tasks
                WHERE strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')
                """
            )
            # rowcount mengembalikan jumlah task yang dipindahkan.
            return cursor.rowcount
