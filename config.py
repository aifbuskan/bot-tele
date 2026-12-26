"""Konfigurasi aplikasi bot Telegram."""

# Modul ini memuat variabel lingkungan yang dibutuhkan oleh seluruh aplikasi.
import hashlib
import logging
import os
import secrets
from pathlib import Path

# python-dotenv digunakan untuk membaca file rahasia .env.
from dotenv import load_dotenv

# Direktori root proyek digunakan sebagai acuan aman untuk file database dan .env.
BASE_DIR = Path(__file__).resolve().parent

# Muat .env dari root proyek; jangan log atau hardcode nilainya.
load_dotenv(BASE_DIR / ".env")

# Token bot Telegram. Harus diisi dengan token asli dari BotFather.
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
TELEGRAM_BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME", "").lstrip("@")
# Kredensial AI opsional; prompt dikirim hanya setelah pengguna memakai /ask.
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
# URL publik aplikasi, dipakai oleh scheduled task keep-alive.
BASE_URL = os.getenv("BASE_URL", "").rstrip("/")
FLASK_SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "")
if not FLASK_SECRET_KEY and BOT_TOKEN:
    FLASK_SECRET_KEY = hashlib.sha256(f"{BOT_TOKEN}:dashboard-session".encode()).hexdigest()
if not FLASK_SECRET_KEY:
    FLASK_SECRET_KEY = secrets.token_urlsafe(48)
DASHBOARD_ORIGINS = tuple(
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "DASHBOARD_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
)
SESSION_COOKIE_SECURE = os.getenv(
    "SESSION_COOKIE_SECURE", "true" if BASE_URL.startswith("https://") else "false"
).lower() in {"1", "true", "yes"}
SESSION_COOKIE_SAMESITE = os.getenv(
    "SESSION_COOKIE_SAMESITE", "None" if SESSION_COOKIE_SECURE else "Lax"
)
# Lokasi SQLite. Relative path dipetakan terhadap root proyek.
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "todo.db")))
if not DB_PATH.is_absolute():
    DB_PATH = BASE_DIR / DB_PATH
# Zona waktu yang dapat dipakai aplikasi untuk penanganan waktu lokal.
TZ = os.getenv("TZ", "Asia/Jakarta")
# Per-process command limits remain intentionally in-memory for the WSGI deployment.
ADD_RATE_LIMIT = int(os.getenv("ADD_RATE_LIMIT", "10"))
ASK_RATE_LIMIT = int(os.getenv("ASK_RATE_LIMIT", "5"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
TELEGRAM_UPDATE_CONCURRENCY = int(os.getenv("TELEGRAM_UPDATE_CONCURRENCY", "5"))
# Tingkat log; nilainya dinormalisasi menjadi huruf kapital.
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# Konfigurasi logging global untuk seluruh modul produksi.
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
