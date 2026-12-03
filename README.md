# Bot Telegram To-Do

Bot Telegram webhook ringan dengan SQLite untuk PythonAnywhere Free Tier.

Lihat [desain sistem](docs/SYSTEM_DESIGN.md) untuk arsitektur, batas modul, alur data, keamanan, dan trade-off operasional.

## Fitur

- `/start`, `/help`
- `/add <teks>[, <teks>, ...] [--due YYYY-MM-DD]`, `/list`, `/done <id>`, `/edit <id> <teks>`, `/delete <id>`
- `/stats` untuk ringkasan task aktif dan arsip
- `/note <teks>` untuk catatan harian; `/note` membaca hari ini dan `/note YYYY-MM-DD` membaca tanggal tertentu
- `/list` menampilkan semua task aktif (pending dan done), bukan hanya task bulan berjalan
- `/archive [tahun] [bulan]` untuk semua arsip tahun ini, bulan tertentu, atau tahun kustom
- Tanggal pembuatan task pada `/list` dan `/archive`
- `/ask <pertanyaan>` untuk bantuan Groq AI
- Isolasi task per user Telegram
- Retry Telegram untuk `/add` tidak membuat task duplikat
- ID task aktif dimulai dari `#1` setiap bulan
- Arsip otomatis bulanan

Contoh `/add task1, task2, task3` menambahkan tiga task sekaligus. Maksimal 10 task per command dan tiap task maksimal 500 karakter.
Tambahkan `--due YYYY-MM-DD` di akhir command untuk menetapkan tenggat yang sama pada semua task, misalnya `/add laporan, rapat --due 2026-12-10`. Tenggat ditampilkan di `/list` dan tetap terbawa ke arsip.

`/archive` tanpa argumen menampilkan semua tahun, dipisah per tahun dan bulan dengan tahun terbaru lebih dulu. `/archive 2026` memfilter tahun 2026; `/archive 3` atau `/archive Mar` memilih bulan Maret tahun berjalan; `/archive 2025 Okt` memilih Oktober 2025. Nama bulan Indonesia dan Inggris, singkatan, nomor bulan, serta format lama `YYYY-MM` didukung.

`/ask` mengirim prompt, maksimal 30 task pending bulan berjalan, dan semua task selesai pengguna (termasuk arsip) ke Groq agar saran lebih relevan. Bot memberi tahu sebelum mengirim; data pengguna lain tidak disertakan.

## Pengembangan Lokal

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python scripts/init_db.py
pytest -q
ruff check .
ruff format .
```

Untuk menjalankan Flask lokal:

```bash
flask --app app run --debug
```

Jangan jalankan polling. Konfigurasi webhook dilakukan melalui script terpisah setelah deploy.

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

5. Jalankan `python scripts/init_db.py`.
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

7. Reload web app, lalu buka `/healthz`; respons harus `200 ok`.
8. Jalankan manual:

    ```bash
    python scripts/set_webhook.py https://<user>.pythonanywhere.com
    ```

9. Buat satu Scheduled Task harian pukul `00:05` server time:

    ```bash
    python /home/<user>/todo_bot/scripts/daily_job.py
    ```

    Task ini melakukan keep-alive dan arsip bulanan.

## Migrasi ID di PythonAnywhere

Setelah mengunggah kode terbaru, jalankan dari Bash PythonAnywhere pada direktori proyek. Buat backup konsisten SQLite terlebih dahulu (sesuaikan nama backup bila sudah ada):

```bash
cd /home/<user>/todo_bot
python -c "import sqlite3; from config import DB_PATH; source=sqlite3.connect(DB_PATH); backup=sqlite3.connect(str(DB_PATH)+'.before-monthly-id-migration'); source.backup(backup); backup.close(); source.close()"
python scripts/migrate_monthly_task_ids.py
```

Migrasi mengarsipkan task dari bulan sebelumnya dan memberi nomor ulang task aktif bulan ini mulai dari `#1`, berdasarkan waktu pembuatan. Data task tetap dipertahankan. Setelah migrasi, reload Web App dan gunakan `/list` untuk melihat ID terbaru; ID task yang sudah pernah ditampilkan dapat berubah.

## Rollback

Untuk rollback kode, redeploy versi sebelumnya dan biarkan tabel `processed_updates`, `task_id_period`, dan `daily_notes` tetap ada. Migrasi ID tidak menghapus task, tetapi mengubah ID task aktif; pulihkan backup database yang dibuat sebelum migrasi bila perlu mengembalikan ID lama.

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
- `bot_handlers.py`: facade kompatibilitas untuk import lama.

Arah dependency:

```text
app.py -> telegram_handlers -> services -> database -> SQLite
                             -> ai_service -> Groq
services -> domain
```

Gunakan `TaskService` untuk mengakses data dan jangan menambah SQL di handler atau Flask. Untuk menambah command baru, implementasikan di `telegram_handlers/commands.py`, daftarkan di `telegram_handlers/application.py`, lalu tambahkan test dan `/help`.
