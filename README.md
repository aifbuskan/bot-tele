# Bot Telegram To-Do

Bot Telegram webhook ringan dengan SQLite untuk PythonAnywhere Free Tier.

Lihat [desain sistem](docs/SYSTEM_DESIGN.md) untuk arsitektur, batas modul, alur data, keamanan, dan trade-off operasional.

## Fitur

- Dashboard React dengan login Telegram terverifikasi untuk task, arsip, statistik, dan story harian
- `/start`, `/help`
- `/add <teks>[, <teks>, ...] [--due YYYY-MM-DD]`, `/list`, `/pending`, `/done <id> [id ...]`, `/edit <id> <teks>`, `/delete <id>`
- `/stats` untuk ringkasan task aktif dan arsip
- `/story <teks>` menyimpan story hari ini; `/story` membaca hari ini, `/story YYYY-MM-DD`, `/story YYYY-MM`, atau `/story YYYY` membaca sesuai hari/bulan/tahun, `/story edit <id> <teks>` mengubah, `/story delete <id>` menghapus, dan `/story ai [YYYY | YYYY-MM | YYYY-MM-DD]` merangkum melalui Groq
- `/note` tersedia sementara sebagai alias kompatibilitas dan mengarahkan pengguna ke `/story`
- `/list` memisahkan task belum selesai dan selesai, lalu mengelompokkan task berdasarkan bulan dan tanggal agar ringkas dibaca
- `/pending` menampilkan hanya task aktif berstatus pending milik user
- `/archive [YYYY]`, `/archive YYYY-MM`, `/archive YYYY bulan`, atau `/archive Mar` untuk memilih seluruh tahun atau satu bulan; nama/singkatan bulan berdiri sendiri memakai tahun berjalan
- Tanggal pembuatan task dan waktu penyelesaian pada `/list` dan `/archive`
- `/ask <pertanyaan>` untuk bantuan Groq AI
- `/recap [YYYY]`, `/recap [YYYY-MM]`, atau nama/singkatan bulan untuk rekap tahunan/bulanan AI; nama bulan berdiri sendiri memakai tahun berjalan
- Isolasi task per user Telegram
- Retry Telegram untuk `/add` tidak membuat task duplikat
- ID task aktif dimulai dari `#1` setiap bulan dan dirapatkan kembali setelah task dihapus
- Arsip otomatis saat bulan berganti, termasuk pergantian tahun

Contoh `/add task1, task2, task3` menambahkan tiga task sekaligus. Maksimal 10 task per command dan tiap task maksimal 500 karakter.
Tambahkan `--due YYYY-MM-DD` di akhir command untuk menetapkan tenggat yang sama pada semua task, misalnya `/add laporan, rapat --due 2026-12-10`. Tenggat ditampilkan di `/list` dan tetap terbawa ke arsip.
Setelah task dihapus, ID task aktif disusun ulang berurutan mulai dari `#1`; karena ID unik secara global, ID task pengguna lain juga dapat berubah.

`/archive` tanpa argumen menampilkan semua tahun, dipisah per tahun dan bulan dengan tahun terbaru lebih dulu. Input tahun seperti `/archive 2026` menampilkan seluruh isi tahun itu. Bulan dapat disertai tahun, misalnya `/archive 2026-03` atau `/archive 2025 Okt`. Nama atau singkatan bulan tanpa tahun, seperti `/archive Mar` atau `/archive Maret`, memakai tahun berjalan. Format lama `YYYY-MM` tetap didukung.

`/ask` mengirim prompt, maksimal 30 task pending bulan berjalan, dan semua task selesai pengguna (termasuk arsip) ke Groq agar saran lebih relevan. Bot memberi tahu sebelum mengirim; data pengguna lain tidak disertakan.

`/story` mendukung pembacaan harian `YYYY-MM-DD`, bulanan `YYYY-MM`, tahunan `YYYY`, serta nama/singkatan bulan yang memakai tahun berjalan. `/story ai [YYYY-MM-DD]`, `/story ai YYYY-MM`, atau `/story ai YYYY` merangkum seluruh story pada periode tersebut, membedakan hal baik dan hal buruk/tantangan, serta memberi satu langkah ringan berikutnya. Tanpa tanggal, story hari ini dirangkum. Bot memberi tahu sebelum story dikirim ke Groq dan menggunakan batas rate limit AI yang sama dengan `/ask`; periode mendatang ditolak.

`/recap` membuat rekap tahunan atau bulanan dari task dan story milikmu. Tanpa argumen memakai bulan berjalan sampai hari ini; `/recap YYYY-MM` atau nama/singkatan bulan memilih satu bulan pada tahun yang ditentukan/berjalan, dan `/recap YYYY` memilih seluruh tahun. Task dihitung mengikuti batas kalender zona `TZ`; rekap mencakup task yang dibuat pada periode tersebut dan task yang selesai pada periode tersebut, termasuk task yang dibuat sebelumnya. Statistik dihitung dari seluruh data; teks konteks AI dibatasi 16.000 karakter. Sebelum request, bot memberi tahu bahwa statistik dan konteks task/story dikirim ke Groq. Batas penggunaannya mengikuti rate limit AI `/ask`. Fitur tidak mengubah schema; data story tetap berada di `daily_notes`.

## Dashboard API

Dashboard memakai Login Widget Telegram dan memverifikasi signature serta umur `auth_date` di server. Session menggunakan cookie HttpOnly; semua perubahan data memerlukan token CSRF. API tidak menerima `user_id` dari browser, melainkan mengambilnya dari identitas Telegram yang sudah diverifikasi.
Endpoint `/api/me` dan login Telegram menyertakan zona waktu konfigurasi server (`TZ`) agar tanggal story hari ini pada dashboard konsisten dengan tanggal yang digunakan bot. Maksimal panjang story adalah 3000 karakter.

- `GET /api/me`, `POST /api/auth/telegram`, `POST /api/auth/logout`
- `GET/POST /api/tasks`, `PATCH/DELETE /api/tasks/<id>`
- `GET /api/archive`, `GET /api/stats`
- `GET/POST /api/stories`, `PATCH/DELETE /api/stories/<id>`
- Endpoint lama `/api/notes` tetap tersedia sebagai alias dan memakai tabel `daily_notes` yang sama; respons daftar/penyimpanan menyertakan properti `notes` dan `stories` agar klien lama maupun baru tetap bekerja. Endpoint lama hanya akan dipertimbangkan untuk dihapus dalam rilis breaking terpisah setelah klien lama bermigrasi dan ada pengumuman; belum ada tanggal penghapusan.

### Migrasi penyimpanan story

Data lama tetap berada di tabel `daily_notes`; tidak ada rename tabel atau pemindahan isi, sehingga seluruh catatan lama dapat dibaca sebagai story tanpa kehilangan data. Sebelum menjalankan migrasi kompatibilitas pada deployment, jalankan `python scripts/migrate_story_storage.py`. Script membuat backup SQLite konsisten bernama `todo.db.pre-story-<UTC timestamp>.bak` di direktori database sebelum menjalankan inisialisasi skema idempoten.

Rollback kode cukup dengan redeploy versi sebelumnya; jangan hapus atau rename `daily_notes`. Migrasi tidak mengubah kolom atau isi tabel story, sehingga backup hanya perlu dipulihkan jika terjadi kerusakan data lain. Untuk memulihkan backup, hentikan web app dan scheduled task, salin backup ke lokasi database aktif, lalu hidupkan kembali layanan.

Siapkan domain bot di BotFather dengan `/setdomain`. Jangan gunakan `FLASK_SECRET_KEY` placeholder di produksi; buat secret acak stabil dan masukkan origin publik yang tepat ke `DASHBOARD_ORIGINS`.

### Deploy frontend di Vercel dan API di PythonAnywhere

1. Pada Vercel, buka **Project Settings → Deployment Protection**. Pastikan deployment production yang digunakan publik dan tidak dialihkan ke Vercel SSO. Error asset yang berakhir di `vercel.com/sso-api` berarti proteksi Vercel sedang menangkap file JavaScript; API CORS tidak dapat memperbaiki redirect asset tersebut. Jangan membuka preview deployment privat; gunakan production domain yang memang ingin dipublikasikan.
2. Tambahkan `VITE_API_BASE_URL=https://<user>.pythonanywhere.com` sebagai environment variable Vercel untuk Production, lalu redeploy agar URL API masuk ke build frontend.
3. Di `.env` PythonAnywhere, masukkan origin Vercel production ke `DASHBOARD_ORIGINS`, dan set `SESSION_COOKIE_SECURE=true` serta `SESSION_COOKIE_SAMESITE=None`. Reload Flask setelah perubahan.
4. Di BotFather, jalankan `/setdomain` dan gunakan hostname Vercel production yang sama. Pastikan `TELEGRAM_BOT_USERNAME` sesuai username bot tanpa `@`.
5. Buka kembali domain production, bukan URL preview dengan deployment protection. `/api/me` pada API PythonAnywhere harus menjawab JSON, dan login Telegram baru bisa dilakukan setelah bundle JS terbuka serta konfigurasi domain beres.

Untuk menghindari cookie lintas-site pihak ketiga diblokir browser, opsi paling stabil adalah menyajikan `frontend/dist` dari Flask pada domain yang sama dengan API. Jika frontend tetap di Vercel, browser perlu mengizinkan cookie lintas-site untuk API PythonAnywhere.

## Pengembangan Lokal

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python scripts/init_db.py
cd frontend && npm install && npm run build && cd ..
pytest -q
ruff check .
ruff format .
```

Untuk menjalankan Flask lokal:

```bash
flask --app app run --debug
```

Untuk mengembangkan React dengan hot reload, jalankan Flask pada port 5000 lalu di terminal lain:

```bash
cd frontend
npm run dev
```

Buka `http://localhost:5173`; Vite meneruskan `/api` ke Flask. Build production disajikan Flask di `/` setelah `npm run build` menghasilkan `frontend/dist`.

Jangan jalankan polling. Konfigurasi webhook dilakukan melalui script terpisah setelah deploy.

## Diagnosis dan Latensi

Processor Telegram menggunakan satu `Application` dan event loop per proses WSGI, menginisialisasi sekali, lalu mengirim update valid untuk diproses concurrent dengan batas default 5 (`TELEGRAM_UPDATE_CONCURRENCY`). Endpoint memberi HTTP 200 setelah update dijadwalkan, tanpa menunggu handler atau Groq. Tidak ada polling, antrean persisten, atau worker terpisah. Counter pending, deduplikasi webhook, dan limiter bersifat per proses; jumlah worker WSGI harus dicek pada konfigurasi hosting.

Log terstruktur mengukur `webhook_received`, `update_parsed`, `handler_start`, `db_start`, `db_connection_opened`/`db_connection_closed`, `db_end`, `ai_start`/`ai_end`, `response_sent`, dan durasi total command. `response_sent` berarti handler selesai menunggu balasan Telegram (jika ada) dan dapat mencakup waktu jaringan outbound. Log tidak boleh memuat payload, teks task/story, prompt/jawaban AI, token, atau API key. Pada production, bandingkan timing log aplikasi dengan access log WSGI untuk durasi request; pastikan access log tidak menyimpan token pada path `/webhook/`.

Jalankan `python scripts/diagnose_latency.py` untuk benchmark sintetis query `/list`, `/pending`, `/archive`, `/stats`, serta ukuran DB/WAL dan jumlah row ledger pada database `DB_PATH`. Ini bukan ukuran respons Telegram/Groq production. Skrip tidak mengirim request ke layanan eksternal. `scripts/set_webhook.py` melaporkan `pending_update_count`, `max_connections`, dan `allowed_updates`; opsi `--drop-pending-updates` hanya digunakan saat sengaja membersihkan update tertunda ketika mendaftarkan ulang webhook. Periksa bahwa webhook aktif dan tidak ada polling lain yang berjalan.

Baseline production sebelum perubahan belum direkam dan belum ada log deployment pascaperubahan, sehingga angka sebelum/sesudah production belum dapat dibandingkan. Setelah deploy, ukur perintah dalam kondisi sebanding; sensasi lambat juga dapat berasal dari jaringan, aplikasi Telegram, atau perangkat pengguna. Keep-alive harian memanggil `/healthz` yang ringan, tetapi tidak menjamin cold start hilang di antara request PythonAnywhere Free Tier.

Daily job mempertahankan satu backup konsisten terbaru di `data/todo.db.backup` (ditimpa atomik setiap hari sebelum arsip dan pruning), sehingga disk hanya menampung satu snapshot tambahan. Sebelum rollback, redeploy versi kode terdahulu dan reload WSGI; jangan hapus file database atau `processed_updates`. Backup dapat dipakai untuk pemulihan database jika diperlukan.

## Deploy PythonAnywhere

1. Upload project ke `/home/<user>/todo_bot`.
2. Buat virtualenv. Jika `virtualenvwrapper` tersedia:

    ```bash
    mkvirtualenv --python=/usr/bin/python3.10 todoenv
    ```

    Jika muncul `virtualenvwrapper could not find virtualenv`, gunakan `venv` bawaan:

    ```bash
    cd /home/<user>/todo_bot
    python3.10 -m venv $HOME/.virtualenvs/todoenv
    source $HOME/.virtualenvs/todoenv/bin/activate
    ```

    Jika `python3.10` belum tersedia, pilih versi Python yang ditampilkan PythonAnywhere (misalnya `python3.11` atau `python3.12`) dan pastikan versi itu dipilih juga pada halaman Web App.

3. Install: `pip install -r requirements.txt`.
4. Buat `.env` di root proyek. Untuk akun `jbook`, isi seperti:

    ```dotenv
    BOT_TOKEN=<token nyata dari BotFather>
    TELEGRAM_BOT_USERNAME=<username bot tanpa @>
    FLASK_SECRET_KEY=<secret acak kuat minimal 32 karakter>
    DASHBOARD_ORIGINS=https://jbook.pythonanywhere.com
    SESSION_COOKIE_SECURE=true
    BASE_URL=https://jbook.pythonanywhere.com
    DB_PATH=data/todo.db
    LOG_LEVEL=INFO
    TZ=Asia/Jakarta
    GROQ_API_KEY=<groq-api-key>
    GROQ_MODEL=openai/gpt-oss-20b
    ```

    Buat dan verifikasi di Bash PythonAnywhere:

    ```bash
    cd /home/jbook/bot-tele
    cp -n .env.example .env
    nano .env
    python -c "from config import BOT_TOKEN; print('BOT_TOKEN configured' if BOT_TOKEN else 'BOT_TOKEN missing')"
    ```

    Jangan masukkan titik tiga `...`, tanda `< >`, kutip, atau nama akun sebagai token. Token didapat dari `@BotFather` melalui `/newbot` atau `/token`.
    Untuk mengaktifkan `/ask`, isi `GROQ_API_KEY` dari dashboard Groq. API key jangan dimasukkan ke Git atau log. Tanpa key, semua command to-do tetap berjalan dan `/ask` memberi pesan konfigurasi.

    Di BotFather, jalankan `/setdomain` dan pilih bot, lalu set domain dashboard (misalnya `jbook.pythonanywhere.com`). Login widget Telegram tidak akan berfungsi sebelum domain ini diotorisasi. Gunakan `TELEGRAM_BOT_USERNAME` tanpa `@`, secret acak stabil pada `FLASK_SECRET_KEY`, dan origin dashboard yang persis pada `DASHBOARD_ORIGINS`.

5. Build frontend pada mesin lokal dengan Node.js 20+ (`cd frontend && npm ci && npm run build`), lalu upload direktori `frontend/dist` bersama proyek. Jalankan `python scripts/init_db.py`.
6. Buat Web App manual. Buka `/var/www/<domain>_wsgi.py`, hapus semua isi lama, lalu salin blok berikut:

    ```python
    import os
    import sys

    path = "/home/jbook/bot-tele"
    if path not in sys.path:
        sys.path.insert(0, path)

    from dotenv import load_dotenv

    load_dotenv(os.path.join(path, ".env"))

    from app import app as application
    ```

    Setiap baris tanpa indentasi harus dimulai pada kolom 1. Jangan gabungkan dengan `jbook.settings` atau `get_wsgi_application()`.

7. Reload web app, lalu buka `/healthz`; respons harus `200 ok`. Dashboard tersedia pada `/`.
8. Jalankan manual:

    ```bash
    python scripts/set_webhook.py https://<user>.pythonanywhere.com
    ```

    Untuk membersihkan update Telegram yang menunggu saat registrasi ulang yang disengaja, tambahkan `--drop-pending-updates`.

9. Buat satu Scheduled Task harian pukul `00:05` server time:

    ```bash
    python /home/<user>/todo_bot/scripts/daily_job.py
    ```

    Task ini melakukan keep-alive, backup konsisten terakhir, arsip bulanan, dan pruning ledger update yang lebih tua dari 90 hari.

## Migrasi ID di PythonAnywhere

Setelah mengunggah kode terbaru, jalankan dari Bash PythonAnywhere pada direktori proyek. Buat backup konsisten SQLite terlebih dahulu (sesuaikan nama backup bila sudah ada):

```bash
cd /home/<user>/todo_bot
python -c "import sqlite3; from config import DB_PATH; source=sqlite3.connect(DB_PATH); backup=sqlite3.connect(str(DB_PATH)+'.before-monthly-id-migration'); source.backup(backup); backup.close(); source.close()"
python scripts/migrate_monthly_task_ids.py
```

Migrasi mengarsipkan task dari bulan sebelumnya dan memberi nomor ulang task aktif bulan ini mulai dari `#1`, berdasarkan waktu pembuatan. Data task tetap dipertahankan. Setelah migrasi, reload Web App dan gunakan `/list` untuk melihat ID terbaru; ID task yang sudah pernah ditampilkan dapat berubah.

## Rollback

Untuk rollback kode, redeploy versi sebelumnya dan biarkan tabel `processed_updates`, `task_id_period`, dan `daily_notes` tetap ada. Migrasi ID tidak menghapus task, tetapi mengubah ID task aktif; pulihkan backup database yang dibuat sebelum migrasi bila perlu mengembalikan ID lama. Rollback story tidak memerlukan perubahan skema: versi sebelumnya tetap membaca data di `daily_notes`.

Untuk menghentikan penerimaan update Telegram:

```bash
python scripts/delete_webhook.py
```

## Pengujian

```bash
pytest -q
ruff check .
ruff format --check .
```

## Struktur Kode dan Pengembangan

Kode dipisahkan berdasarkan tanggung jawab agar mudah dikembangkan:

- `domain/parsing.py`: parser argumen murni tanpa database atau Telegram.
- `domain/formatting.py`: pemformatan tanggal dan label bulan.
- `services/task_service.py`: use case task dan orkestrasi database.
- `services/rate_limiter.py`: pembatas request in-memory.
- `telegram_handlers/commands.py`: adapter perilaku command Telegram.
- `telegram_handlers/application.py`: komposisi Application dan registrasi handler.
- `database.py`: satu-satunya modul yang memiliki koneksi dan SQL SQLite.
- `ai_service.py`: klien Groq tanpa database atau objek Telegram.
- `app.py`: HTTP Flask dan kontrak webhook.
- `api.py`: login Telegram terverifikasi, session/CSRF, dan API data dashboard.
- `frontend/`: React/Vite dashboard dan build production yang disajikan Flask.
- `bot_handlers.py`: facade kompatibilitas untuk import lama.

Arah dependency:

```text
app.py -> telegram_handlers -> services -> database -> SQLite
                             -> ai_service -> Groq
services -> domain
```

Gunakan `TaskService` untuk mengakses data dan jangan menambah SQL di handler atau Flask. Untuk menambah command baru, implementasikan di `telegram_handlers/commands.py`, daftarkan di `telegram_handlers/application.py`, lalu tambahkan test dan `/help`.
