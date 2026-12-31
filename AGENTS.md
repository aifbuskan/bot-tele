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
| Dashboard | React + Vite, served as static build by Flask |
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
`Browser -> Flask /api -> Telegram login verification -> session -> database -> SQLite`.

`Scheduled Task -> scripts/daily_job.py -> keep-alive + arsip bulanan`.

## 4. Struktur Repo

- `app.py`: Flask app, webhook route, health check, dan serving build dashboard.
- `api.py`: API dashboard, verifikasi signature Telegram, session, CSRF, dan data user.
- `bot_handlers.py`: satu fungsi per command dan dispatcher wiring.
- `ai_service.py`: integrasi Groq Chat Completions untuk `/ask` dan rekap bulanan yang diminta pengguna.
- `database.py`: satu-satunya modul yang boleh mengimpor `sqlite3`.
- `frontend/`: React/Vite dashboard; request API mengambil `user_id` dari session, bukan body/query browser.
- `config.py`: environment variables dan konstanta.
- `scripts/init_db.py`: inisialisasi DB idempoten.
- `scripts/set_webhook.py`: registrasi webhook manual.
- `scripts/delete_webhook.py`: cleanup webhook manual.
- `scripts/daily_job.py`: scheduled task gabungan.
- `telemetry.py`: log timing terstruktur tanpa isi pesan atau data rahasia.
- `telegram_handlers/processor.py`: satu lifecycle Telegram per proses WSGI dan dispatch update.
- `scripts/migrate_monthly_task_ids.py`: migrasi satu kali ID task aktif untuk database deployment lama.
- `scripts/migrate_story_storage.py`: backup dan inisialisasi kompatibilitas story tanpa mengubah isi `daily_notes`.
- `services/story_service.py`: use case story dan tanggal lokal berdasarkan `TZ`.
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
    done_at     TEXT,
    due_date    TEXT
);

CREATE TABLE IF NOT EXISTS tasks_archive (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    original_id INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    task_text   TEXT    NOT NULL,
    status      TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    done_at     TEXT,
    archived_at TEXT    NOT NULL DEFAULT (datetime('now')),
    due_date    TEXT
);

CREATE TABLE IF NOT EXISTS processed_updates (
    update_id    INTEGER PRIMARY KEY,
    processed_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS task_id_period (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    month     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    note_date  TEXT    NOT NULL,
    note_text  TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_status
    ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_created
    ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_archive_month
    ON tasks_archive(substr(created_at, 1, 7));
CREATE INDEX IF NOT EXISTS idx_daily_notes_user_date
    ON daily_notes(user_id, note_date);
```

Aturan:
- Semua fungsi database menerima `user_id` dan memfilter query dengannya.
- Setiap operasi membuka dan menutup koneksi sendiri.
- Operasi tulis dibungkus `with conn:`.
- Tidak ada koneksi global SQLite.
- `processed_updates` menyimpan `update_id` Telegram untuk mencegah retry `/add` membuat task ganda; pencatatan update dan task harus satu transaksi.

## 6. Spesifikasi Command

| Command | Argumen | Perilaku |
|---|---|---|
| `/start` | — | Sapaan + daftar command |
| `/help` | — | Penjelasan tiap command |
| `/add` | teks wajib; item dipisahkan koma; `--due YYYY-MM-DD` opsional | Tambah hingga 10 task pending dengan tenggat opsional bersama |
| `/list` | — | Semua task aktif dipisah menjadi belum selesai dan selesai; task selesai terbaru ditampilkan lebih dahulu |
| `/pending` | — | Semua task aktif berstatus pending milik user |
| `/done` | `<id> [id ...]` | Tandai satu atau beberapa task milik user selesai; ID dipisahkan spasi atau koma |
| `/edit` | `<id> <teks>` | Ubah teks task aktif milik user |
| `/delete` | `<id>` | Hapus task milik user dan rapatkan kembali ID task aktif |
| `/stats` | — | Ringkasan task aktif dan arsip |
| `/story` | `[teks atau YYYY-MM-DD/YYYY-MM/YYYY]`, `edit <id> <teks>`, `delete <id>`, `ai [YYYY-MM-DD/YYYY-MM/YYYY]` | Tambah, tampilkan hari/bulan/tahun, ubah, hapus, atau ringkas story milik user |
| `/archive` | `[YYYY] [bulan]` | Tanpa argumen tampilkan semua arsip dikelompokkan per tahun dan bulan; tahun mengambil seluruh isinya; bulan harus disertai tahun |
| `/ask` | pertanyaan | Minta bantuan Groq AI menggunakan prompt yang dikirim pengguna |
| `/recap` | `[YYYY] [atau YYYY-MM]` | Buat rekap tahunan atau bulanan AI dari task dan story milik pengguna; tanpa argumen memakai bulan berjalan hingga hari ini |

Aturan tambahan:
- `/list` kosong: `Belum ada task. Tambah dengan /add <teks>`.
- `/add` hanya boleh membuat task sekali untuk satu Telegram `update_id`; command baru dari pengguna memiliki ID baru dan tetap membuat task baru.
- ID task aktif dimulai dari 1 setiap bulan. Saat bulan berganti, task lama diarsipkan dan ID task aktif bulan baru disusun ulang dalam transaksi.
- Setelah task aktif berhasil dihapus, seluruh ID task aktif disusun ulang berurutan mulai dari 1 berdasarkan waktu pembuatan dalam transaksi yang sama. ID task aktif milik user lain dapat ikut berubah karena ID merupakan primary key global.
- `/add task1, task2, task3` menambahkan beberapa task dalam satu command; item kosong ditolak.
- Maksimal 10 task per command `/add`; `task_text` maksimal 500 karakter per item.
- `/add task1, task2 --due 2026-12-10` memberi tenggat sama kepada semua task dalam satu command; format harus `YYYY-MM-DD`.
- `/edit <id> <teks>` hanya mengubah task aktif milik user; teks maksimal 500 karakter.
- `/stats` menghitung task pending/selesai yang aktif dan diarsipkan milik user.
- `/story <teks>` menyimpan story pada tanggal lokal hari ini berdasarkan `TZ`; beberapa story per hari didukung. `/story` menampilkan story hari ini dan `/story YYYY-MM-DD` menampilkan tanggal tertentu dengan ID story. `/story edit <id> <teks>` mengubah story dan `/story delete <id>` menghapusnya; semua operasi membatasi `user_id`. Teks story wajib berisi teks dan maksimal 3000 karakter. `/note` tersedia sementara sebagai alias yang mengarahkan pengguna ke `/story`.
- `/story` mendukung pembacaan harian `YYYY-MM-DD`, bulanan `YYYY-MM`, tahunan `YYYY`, serta nama/singkatan bulan berdiri sendiri yang memakai tahun berjalan. `/story ai [YYYY-MM-DD]`, `/story ai YYYY-MM`, atau `/story ai YYYY` merangkum seluruh story pada periode tersebut, membedakan hal baik dan hal buruk/tantangan, serta memberi langkah ringan berikutnya. Tanpa tanggal memakai hari ini; periode mendatang ditolak. Sebelum request, beri tahu bahwa story dikirim ke Groq dan gunakan batas rate-limit AI `/ask`.
- Rate-limit maksimal 10 `/add` per user per 60 detik, in-memory.
- `/list` menampilkan task aktif pada dua bagian, belum selesai lebih dahulu lalu selesai. Tiap bagian dikelompokkan berdasarkan bulan dan hari lokal; task pending memakai tanggal dibuat dan task selesai memakai tanggal selesai, keduanya dalam zona `TZ`. Task selesai dalam satu hari diurutkan paling baru dahulu. `/archive` tetap mengelompokkan berdasarkan tahun dan bulan serta menampilkan tanggal dibuat dan waktu selesai.
- Task dari bulan sebelumnya diarsipkan oleh scheduled task harian; perbandingan periode `YYYY-MM` juga mengarsipkan task bulan Desember saat tahun berganti. Arsip mempertahankan status, `created_at`, `done_at`, dan tenggat.
- `/archive` tanpa argumen menampilkan arsip semua tahun, dengan pemisah tahun dan bulan; input tahun memilih seluruh arsip tahun tersebut. Bulan dapat disertai tahun, seperti `/archive 2025 Okt` atau `/archive 2025-10`; nama/singkatan bulan berdiri sendiri, seperti `/archive Mar`, memakai tahun berjalan. Format lama `YYYY-MM` tetap diterima.
- `/ask` menerima prompt maksimal 1000 karakter dan dibatasi 5 request per user per 60 detik, in-memory.
- `/ask` mengirim prompt command, maksimal 30 task pending bulan berjalan, dan seluruh task selesai milik user dari tabel aktif maupun arsip ke Groq; task selesai tidak boleh dipangkas berdasarkan jumlah atau panjang teks. Beri tahu user sebelum request dikirim.
- `/recap [YYYY]`, `/recap [YYYY-MM]`, atau nama/singkatan bulan memilih periode tahunan/bulanan; tanpa argumen memakai bulan berjalan hingga hari ini. Nama atau singkatan bulan berdiri sendiri memakai tahun berjalan. Tahun/bulan mendatang atau format invalid ditolak. Rekap mencakup task yang dibuat pada periode itu, task yang selesai pada periode itu (termasuk yang dibuat lebih awal), serta seluruh story periode tersebut milik user. Statistik dihitung akurat di database; teks konteks AI dibatasi 16.000 karakter dan data yang tidak muat ditandai ke model. Beri tahu pengguna bahwa statistik dan konteks task/story dikirim ke Groq sebelum request. Rekap menggunakan batas rate-limit AI yang sama dengan `/ask`.
- Request Groq harus memakai timeout dan tidak boleh memblokir event loop handler.
- Gunakan HTML escape untuk input user bila memakai mode HTML.
- Pesan non-command: `Gunakan /help untuk melihat daftar command.`
- Error ID tidak ada atau bukan milik user harus ramah.

## 7. Skrip Operasional

- `init_db.py`: inisialisasi DB idempoten.
- `set_webhook.py`: registrasi webhook manual.
- `delete_webhook.py`: hapus webhook manual.
- `daily_job.py`: keep-alive, backup konsisten yang ditimpa harian, arsip bulanan, dan pruning ledger.
- `migrate_monthly_task_ids.py`: migrasi satu kali database deployment agar ID task aktif bulan ini dimulai dari 1.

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
GROQ_API_KEY=<groq-api-key>
GROQ_MODEL=openai/gpt-oss-20b
ADD_RATE_LIMIT=10
ASK_RATE_LIMIT=5
RATE_LIMIT_WINDOW_SECONDS=60
TELEGRAM_UPDATE_CONCURRENCY=5
```

Dilarang commit `.env`, log token/API key, atau hardcode rahasia. `GROQ_API_KEY` opsional untuk deployment tanpa fitur AI.

## 9. Logging

- Gunakan `logging`, bukan `print()` di modul produksi.
- Format: `%(asctime)s %(levelname)s %(name)s %(message)s`.
- Log webhook berisi `user_id` dan jenis update, bukan isi task.
- Log timing terstruktur berisi fase, durasi, command, status, dan metadata non-konten; jangan log token, teks pesan, prompt, atau jawaban AI.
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

## 14. Prinsip Desain Sistem

Sistem wajib mengikuti prinsip berikut agar tetap sederhana tetapi solid:

1. **Single responsibility** — `app.py` hanya HTTP/webhook, `bot_handlers.py` hanya parsing dan respons, `database.py` hanya SQL, script hanya operasi CLI/scheduled task.
2. **Boring architecture** — jangan menambah framework, ORM, queue, cache, atau microservice bila SQLite dan Flask sudah mencukupi.
3. **Fail safely** — request Telegram tetap dikembalikan HTTP 200; kegagalan internal dicatat, bukan dikirim sebagai stack trace ke user.
4. **Defense in depth** — validasi token URL, validasi payload, validasi argumen, kepemilikan task, dan escape input.
5. **Least surprise** — output command konsisten, argumen invalid ramah, dan task hanya ditangani milik `effective_user.id`.
6. **Idempotency** — arsip dan inisialisasi database aman dijalankan berulang.
7. **No global database connection** — setiap operasi membuka koneksi, menjalankan operasi, lalu menutupnya.
8. **Small fast webhook** — tidak ada polling, outbound bootstrap, pekerjaan berat, atau loop tak terbatas dalam request webhook.
9. **Privacy by design** — log tidak boleh berisi BOT_TOKEN, teks task, data pribadi, atau stack trace ke Telegram.
10. **Maintainability** — komentar menjelaskan alasan dan alur, bukan sekadar menerjemahkan satu baris kode.

## 15. Model Arsitektur dan Batas Modul

### Dependency direction

```text
Telegram -> app.py -> bot_handlers.py -> database.py -> SQLite
                              -> ai_service.py -> Groq API

Scheduled task -> scripts/daily_job.py -> keep-alive HTTP -> database.py
```

Larangan dependency:

- `database.py` tidak boleh mengimpor Flask atau telegram.
- `ai_service.py` hanya menangani request Groq; jangan masukkan query SQLite atau handler Telegram.
- `bot_handlers.py` tidak boleh membuka koneksi SQLite atau menjalankan SQL.
- `app.py` tidak boleh memuat logika bisnis, parsing ID, atau mutasi database.
- Handler tidak boleh mengirim exception atau stack trace kepada user.
- Script tidak boleh mengandung SQL magic; panggil fungsi database.

## 16. Reliability dan Concurrency

- SQLite wajib memakai WAL dan foreign keys.
- Operasi tulis wajib commit/rollback melalui `with conn:` atau context setara.
- `/done` dan `/delete` wajib memfilter `id` dan `user_id` pada query database.
- Penghapusan task aktif dan penomoran ulang ID task aktif wajib menjadi satu transaksi; ID disusun global karena `tasks.id` adalah primary key global.
- Telegram dapat mengirim update berulang, sehingga efek ganda harus dihindari.
- `python-telegram-bot.Application.initialize()` boleh dijalankan sebelum handler diproses.
- Jangan panggil `setWebhook()` saat startup Flask.
- Rate limit in-memory akan reset saat proses WSGI restart.
- Direktori `data/` dan file SQLite/WAL/SHM wajib dapat ditulis oleh web app.
- `telegram_handlers/processor.py` memakai satu `Application` dan event loop per proses WSGI; `initialize()` dijalankan satu kali per proses.
- Update valid dijadwalkan untuk diproses setelah endpoint memberi HTTP 200. Ini mengurangi retry karena handler lambat; kegagalan setelah ACK harus terlihat pada log karena Telegram tidak diminta mengirim ulang.
- Pemrosesan update concurrent dibatasi oleh `TELEGRAM_UPDATE_CONCURRENCY` (default 5), tanpa polling, antrean persisten, atau worker terpisah. Counter pending dan deduplikasi webhook bersifat per proses; deployment multi-worker tidak berbagi state in-memory.
- Koneksi SQLite tetap singkat dan per operasi. Setiap koneksi menerapkan `busy_timeout=5000`, `synchronous=NORMAL`, dan foreign keys; WAL disetel saat inisialisasi. Jangan menahan transaksi saat meminta Groq.
- Timing log mencakup fase webhook, dispatch/handler, akses database, Groq, balasan Telegram, dan durasi command. Log hanya boleh memuat durasi serta metadata seperti `update_id`, `user_id`, nama command, status, dan jumlah pending; dilarang memuat payload/teks.

## 17. Kontrak Webhook

Setiap POST harus:

1. Mengambil JSON payload dengan aman.
2. Membandingkan token URL dengan `BOT_TOKEN`.
3. Mengubah payload menjadi `Update`; payload invalid ditolak secara aman.
4. Melaporkan `user_id` dan jenis/update ID ke log.
5. Menjalankan dispatcher dan merespons Telegram secepat mungkin.
6. Menangkap exception tanpa bocor ke user.

Sesudah payload valid dikonversi menjadi `Update`, endpoint mendaftarkan pemrosesan pada processor per proses lalu merespons HTTP 200 tanpa menunggu handler/Groq. `pending_update_count` dalam log adalah snapshot per proses, bukan jumlah antrean Telegram global. `/healthz` tetap tidak menyentuh DB, Telegram, maupun Groq.

Endpoint `/healthz` wajib ringan dan tidak boleh memanggil Telegram, inisialisasi bot, atau SQL berat.

## 18. Kontrak Command

Setiap handler publik:

- Bernama `cmd_<nama_command>`.
- Memiliki docstring singkat.
- Memiliki type hint pada parameter dan nilai balik.
- Menggunakan `context.args` untuk parsing argumen.
- Memvalidasi teks dan ID sebelum mutasi database.
- Membaca `effective_user.id`, bukan chat ID.
- Memberi balasan sukses yang spesifik.
- Memberi balasan gagal yang ramah dan tidak mengungkap task milik user lain.
- `/ask` wajib memberi tahu bahwa prompt, task pending bulan ini, dan seluruh task selesai (termasuk arsip) dikirim ke penyedia AI. Semua task hanya boleh diambil untuk `effective_user.id`, tidak boleh mencakup task user lain.
- `/recap` wajib memberi tahu bahwa statistik serta konteks task/story bulan terpilih dikirim ke Groq. Semua data harus difilter untuk `effective_user.id`, konteks dibatasi, dan panggilan Groq dijalankan di thread dengan timeout.
- API dashboard memakai `/api/stories`; endpoint `/api/notes` tetap tersedia sebagai alias kompatibilitas selama klien lama digunakan. Keduanya mengakses data `daily_notes` yang sama.

Command tambahan wajib:

1. Ditambahkan ke tabel spesifikasi di §6.
2. Ditambahkan ke `build_application()`.
3. Ditambahkan ke `/help` dan `/start` bila relevan.
4. Memiliki test parser dan handler minimal.

`/ping` dipakai sebagai probe manual dan tidak mengubah database.

## 19. Kontrak Database

Fungsi database publik:

- Bernama `db_<aksi>_<entitas>`.
- Menerima `user_id` bila menyangkut data milik user.
- Menerima `db_path` opsional hanya untuk testing.
- Menggunakan parameter SQL `?`, bukan interpolasi string.
- Mengembalikan tipe sederhana: `int`, `bool`, `dict`, atau `list[dict]`.
- Tidak mengungkap identitas atau task milik user lain.

Perubahan skema:

- Wajib melalui migrasi baru.
- Pembuatan tabel `processed_updates` merupakan migrasi additive; `db_init_database()` harus mempertahankan semua tabel dan task lama.
- `task_id_period` dibuat additive. Migrasi `migrate_monthly_task_ids.py` mengarsipkan task bulan lama dan menyusun ulang ID task aktif bulan ini mulai dari 1 tanpa menghapus teks/status task.
- Tabel `daily_notes` tetap dipertahankan sebagai penyimpanan kompatibel story; data lama dibaca melalui `/story`. Inisialisasi database tidak mengganti nama atau menghapus tabel tersebut.
- Jalankan `scripts/migrate_story_storage.py` secara manual sebelum rollout untuk membuat backup SQLite sebelum inisialisasi additive. Rollback kode tidak memerlukan perubahan database.
- Kolom `due_date` ditambahkan secara additive ke `tasks` dan `tasks_archive`; task lama bernilai `NULL`, sedangkan arsip mempertahankan tenggat.
- Tidak boleh menghapus atau mengubah tabel lama melalui `scripts/init_db.py`.
- Wajib diperbarui pada README dan dokumentasi rollback.
- Wajib memiliki test backward compatibility.

## 20. Keamanan

- `.env` tidak boleh dikomit dan tidak boleh dicetak ke log.
- Dashboard hanya menerima login Telegram dengan signature terverifikasi dan `auth_date` terbaru; API mengambil `user_id` dari session, tidak dari request data.
- Perubahan data dashboard wajib memeriksa CSRF token dan Origin allowlist.
- Token Telegram tidak boleh muncul dalam URL yang disimpan sebagai log aplikasi.
- HTTPS wajib pada `BASE_URL` dan webhook production.
- `.env.example` hanya memakai placeholder; jangan menyimpan token asli.
- Semua input HTML yang ditampilkan wajib di-escape.
- Jangan kirim SQL, file `.env`, token, atau stack trace sebagai balasan Telegram.
- Webhook dengan token URL yang salah harus ditolak.

## 21. Testing dan Quality Gates

Wajib dijalankan sebelum commit:

```bash
pytest -q
ruff check .
ruff format --check .
```

Test minimum:

- CRUD task.
- Isolasi antar-user.
- Filter bulan aktif dan arsip.
- Kepemilikan `/done` dan `/delete`.
- Argumen kosong dan ID bukan angka.
- Format bulan arsip dan rentang bulan.
- Arsip lama idempoten dalam satu transaksi.
- Tidak ada panggilan Telegram API nyata di unit test.
- Health check mengembalikan `200 ok`.

Target coverage:

- Database: minimal 80%.
- Handler: minimal 80%.

Test tidak boleh memakai DB produksi. Gunakan `tmp_path` dan DB sementara.

## 22. Deployment Gates PythonAnywhere

Sebelum deploy:

1. Jalankan unit test dan lint lokal.
2. Pastikan virtualenv memiliki semua dependency.
3. Pastikan `.env` produksi tersedia tetapi tidak dikomit.
4. Pastikan `BOT_TOKEN` tersedia di environment server.
5. Pastikan `BASE_URL` memakai domain PythonAnywhere yang benar.
6. Pastikan WSGI hanya memuat konfigurasi Flask untuk aplikasi ini.
7. Jangan masukkan konfigurasi Django lama atau indentasi WSGI.
8. Jalankan `/healthz` lalu daftar webhook manual.
9. Uji `/start`, `/ping`, `/help`, `/add`, `/list`, `/done`, `/delete`, `/archive`.
10. Pastikan Error log tidak memuat token atau traceback sensitif.

Setelah deploy:

- Reload web app setelah perubahan.
- Periksa webhook melalui `get_webhook_info()`.
- Pastikan scheduled task harian aktif pada pukul `00:05` server time.

## 23. Observability

Log wajib mencakup:

- Jenis dan status update webhook.
- `user_id` untuk event handler, bukan task text.
- Hasil keep-alive dan HTTP status.
- Jumlah row yang diarsipkan.
- Exception yang aman untuk log server.

Log jangan dicetak ke Telegram.

## 24. Workflow Perubahan untuk Agent

Sebelum mengubah kode:

1. Baca dokumen ini dan cari spesifikasi terkait.
2. Identifikasi modul yang paling tepat.
3. Perbarui spesifikasi bila perilaku command berubah.
4. Ubah kode dan test bersamaan.
5. Jalankan test, lint, dan format check.
6. Jangan mengubah skema tanpa migrasi dan README.
7. Jangan menambah dependency luar tanpa pembenaran.
8. Laporkan file yang berubah, hasil validasi, dan langkah rollback bila relevan.

## 25. Pertimbangan Evolusi

Perubahan berikut tidak boleh dilakukan diam-diam:

- Redis atau PostgreSQL.
- ORM berat.
- Background worker atau task queue.
- Notifikasi push/realtime.
- Integrasi kalender.
- Distributed rate limit.
- Multi-tenant SaaS.
- Polling Telegram di produksi.

Fitur baru harus mempertahankan batasan satu Flask app, satu SQLite, dan satu scheduled task harian.

<!-- antislop:start -->
## antislop
For UI, copy, people, mobile layout, code comments, or a pixel clone from a reference, read these installed skill files directly (use these paths even if a same-named global skill exists):
- Core filter, UI, copy, or code comments: `antislop`: `.agents/skills/antislop/SKILL.md`
- Code comments: `antislop-code`: `.agents/skills/antislop-code/SKILL.md`
Before starting UI, web, copy, or code comment work, follow the core's "Two Usage Modes" section in strict order: explicit session instruction first, then global preference, then ask. A session instruction always wins. For a resolved mode, say `antislop active: <mode> (session override).` or `antislop active: <mode> (global preference).` once before presenting findings or making edits, using the actual mode and source. Acknowledging the user's request without naming the source does not replace this notice. For a task with no UI, copy, interface, or comment surface, do not load or apply antislop and do not ask the mode question.
Only an explicit choice of antislop during or after selects a session mode. A request to review, audit, or avoid file edits does not select a mode; read the global preference in that case. Another skill's mode does not select antislop's mode.
If the mode is unresolved, ask during/after and end the response; wait for the answer before any UI review, planning, or concept. For read-only tasks, put the active-mode notice only at the start of the final answer, never in progress messages. For editing tasks, announce before the first edit and omit it from the final answer.
To update antislop later: `npx antislop-ai --update`, or run `npx antislop-ai` and pick Overwrite them.
<!-- antislop:end -->
