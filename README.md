# Bot Telegram To-Do

Bot Telegram webhook ringan dengan SQLite untuk PythonAnywhere Free Tier.

Lihat [desain sistem](docs/SYSTEM_DESIGN.md) untuk arsitektur, batas modul, alur data, keamanan, dan trade-off operasional.

## Fitur

- `/start`, `/help`
- `/add <teks>`, `/list`, `/done <id>`, `/delete <id>`
- `/list` menampilkan semua task aktif (pending dan done), bukan hanya task bulan berjalan
- `/archive [tahun] [bulan]` untuk semua arsip tahun ini, bulan tertentu, atau tahun kustom
- Tanggal pembuatan task pada `/list` dan `/archive`
- `/ask <pertanyaan>` untuk bantuan Groq AI
- Isolasi task per user Telegram
- Retry Telegram untuk `/add` tidak membuat task duplikat
- Arsip otomatis bulanan

Contoh `/archive`: tanpa argumen menampilkan arsip tahun berjalan; `/archive 3` atau `/archive Mar` memilih bulan Maret pada tahun berjalan; `/archive 2025 Okt` memilih Oktober 2025. Nama bulan Indonesia dan Inggris, singkatan, nomor bulan, serta format lama `YYYY-MM` didukung.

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

## Rollback

Untuk menghentikan penerimaan update Telegram:

```bash
python scripts/delete_webhook.py
```

`scripts/init_db.py` membuat tabel `processed_updates` secara additive dan idempoten; task lama tidak diubah. Untuk rollback kode, redeploy versi sebelumnya dan biarkan tabel tersebut tetap ada karena aman diabaikan. Mengirim `/add` baru tetap membuat task baru; deduplikasi hanya berlaku untuk retry dengan `update_id` Telegram yang sama.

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
