# AGENTS.md — Panduan Proyek Bot To-Do Telegram

Dokumen ini adalah **sumber kebenaran** untuk agent dan kontributor manusia.
Jika kode dan dokumen ini bertentangan, dokumen ini menang.

## 1. Tujuan Proyek

Bot Telegram yang mencatat to-do list per user, menyimpan ke SQLite, dan mengarsipkan otomatis setiap pergantian bulan. Target deployment: **PythonAnywhere Free Tier** (WSGI + scheduled task).

**Non-goal:** multi-tenant SaaS, notifikasi push, reminder real-time, integrasi kalender, atau fitur apa pun yang membutuhkan proses long-running.

## 2. Stack & Batasan Platform

| Aspek | Keputusan |
|---|---|
| Bahasa | Python 3.10+ |
| Bot lib | `python-telegram-bot>=20` |
| Web framework | Flask |
| DB | SQLite (`data/todo.db`) |
| Mode update | **Webhook**, bukan polling |
| Scheduler | Satu scheduled task harian |
| Secrets | `.env` + `python-dotenv` |

### Batasan WAJIB

1. Tidak ada `bot.run_polling()` di produksi.
2. Jangan panggil `setWebhook()` saat startup Flask.
3. Hanya SQLite. Jangan tambah ORM, Redis, atau Postgres.
4. Gabungkan keep-alive dan arsip dalam `scripts/daily_job.py`.
5. Token hanya dibaca dari `.env`; `.env` wajib gitignored.

## 3. Arsitektur

`Telegram -> Flask /webhook/<token> -> Update -> bot_handlers -> database -> SQLite`.

`Scheduled Task -> scripts/daily_job.py -> keep-alive + arsip bulanan`.

## 4. Struktur Repo

- `app.py`: Flask app, webhook route, health check.
- `bot_handlers.py`: satu fungsi per command dan dispatcher wiring.
- `database.py`: satu-satunya modul yang boleh mengimpor `sqlite3`.
- `config.py`: environment variables dan konstanta.
- `scripts/init_db.py`: inisialisasi DB idempoten.
- `scripts/set_webhook.py`: registrasi webhook manual.
- `scripts/delete_webhook.py`: cleanup webhook manual.
- `scripts/daily_job.py`: scheduled task gabungan.
- `tests/test_database.py`: unit test database.
- `tests/test_parsing.py`: unit test parsing dan handler.

## 5. Database

Gunakan skema berikut secara persis:

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    task_text   TEXT    NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'done')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    done_at     TEXT
);

CREATE TABLE IF NOT EXISTS tasks_archive (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    original_id INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    task_text   TEXT    NOT NULL,
    status      TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    done_at     TEXT,
    archived_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_status
    ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_created
    ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_archive_month
    ON tasks_archive(substr(created_at, 1, 7));
```

Aturan:
- Semua fungsi database menerima `user_id` dan memfilter query dengannya.
- Setiap operasi membuka dan menutup koneksi sendiri.
- Operasi tulis dibungkus `with conn:`.
- Tidak ada koneksi global SQLite.

## 6. Spesifikasi Command

| Command | Argumen | Perilaku |
|---|---|---|
| `/start` | — | Sapaan + daftar command |
| `/help` | — | Penjelasan tiap command |
| `/add` | teks wajib | Tambah task pending |
| `/list` | — | Task bulan berjalan, pending dan done |
| `/done` | `<id>` | Tandai task milik user selesai |
| `/delete` | `<id>` | Hapus task milik user |
| `/archive` | `[YYYY-MM]` | Tampilkan arsip, default bulan lalu |

Aturan tambahan:
- `/list` kosong: `Belum ada task bulan ini. Tambah dengan /add <teks>`.
- `task_text` maksimal 500 karakter.
- Rate-limit maksimal 10 `/add` per user per 60 detik, in-memory.
- Gunakan HTML escape untuk input user bila memakai mode HTML.
- Pesan non-command: `Gunakan /help untuk melihat daftar command.`
- Error ID tidak ada atau bukan milik user harus ramah.

## 7. Skrip Operasional

- `init_db.py`: buat DB, tabel, dan index; idempoten; exit 0 jika sukses.
- `set_webhook.py`: registrasi webhook manual dan cetak `get_webhook_info`.
- `delete_webhook.py`: hapus webhook manual.
- `daily_job.py`: keep-alive memakai `requests.get(BASE_URL/healthz, timeout=20)`, lalu arsipkan task lama dalam satu transaksi.

Arsipkan dengan pola:
`strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')`.

## 8. Konfigurasi dan Rahasia

`.env.example`:

```text
BOT_TOKEN=123456:ABC-DEF...
BASE_URL=https://<user>.pythonanywhere.com
DB_PATH=data/todo.db
LOG_LEVEL=INFO
TZ=Asia/Jakarta
```

Dilarang commit `.env`, log `BOT_TOKEN`, atau hardcode token.

## 9. Logging

- Gunakan `logging`, bukan `print()` di modul produksi.
- Format: `%(asctime)s %(levelname)s %(name)s %(message)s`.
- Log webhook berisi `user_id` dan jenis update, bukan isi task.
- Exception ditulis sebagai `repr` dan tidak dikirim sebagai stack trace ke user.

## 10. Testing

Wajib menguji:
- CRUD database, isolasi antar-user, filter bulan, dan arsip.
- Parsing argumen kosong, ID bukan angka, dan kepemilikan ID.
- Tidak ada panggilan Telegram API nyata; mock object Telegram bila perlu.
- Target coverage minimum: 80% untuk database dan handlers.

## 11. Deploy PythonAnywhere

1. Upload repo ke `/home/<user>/todo_bot`.
2. Buat virtualenv Python 3.10.
3. Jalankan `pip install -r requirements.txt`.
4. Buat `.env`.
5. Jalankan `python scripts/init_db.py`.
6. Buat web app manual dan muat `app.application` dari WSGI.
7. Reload dan verifikasi `/healthz`.
8. Jalankan `python scripts/set_webhook.py https://<user>.pythonanywhere.com`.
9. Jadwalkan `python /home/<user>/todo_bot/scripts/daily_job.py` pukul `00:05` server time.

## 12. Konvensi Kode

- Type hints pada semua fungsi publik.
- Nama handler: `cmd_<command>`.
- Nama fungsi DB: `db_<aksi>_<entitas>`.
- Docstring singkat pada fungsi publik.
- SQL magic tidak boleh berada di luar `database.py`.
- Format dengan `ruff format` dan lint dengan `ruff check`.

## 13. Perubahan

Perubahan skema memerlukan migrasi dan catatan README. Jangan mengedit `init_db.py` secara destruktif untuk database yang sudah ada.