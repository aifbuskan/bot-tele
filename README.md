# Bot Telegram To-Do

Bot Telegram webhook ringan dengan SQLite untuk PythonAnywhere Free Tier.

## Fitur

- `/start`, `/help`
- `/add <teks>`, `/list`, `/done <id>`, `/delete <id>`
- `/archive [YYYY-MM]`
- Isolasi task per user Telegram
- Arsip otomatis bulanan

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
2. Buat virtualenv: `mkvirtualenv --python=/usr/bin/python3.10 todoenv`.
3. Install: `pip install -r requirements.txt`.
4. Buat `.env` di root dari `.env.example`; isi `BOT_TOKEN`, `BASE_URL`, dan konfigurasi lain.
5. Jalankan `python scripts/init_db.py`.
6. Buat Web App manual. Pada WSGI file gunakan:

```python
import os
import sys

path = "/home/<user>/todo_bot"
if path not in sys.path:
    sys.path.insert(0, path)

from dotenv import load_dotenv

load_dotenv(os.path.join(path, ".env"))

from app import app as application
```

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

## Pengujian

```bash
pytest -q
ruff check .
ruff format --check .
```
