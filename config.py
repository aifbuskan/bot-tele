"""Konfigurasi aplikasi bot Telegram."""

# Modul ini memuat variabel lingkungan yang dibutuhkan oleh seluruh aplikasi.
import logging
import os
from pathlib import Path

# python-dotenv digunakan untuk membaca file rahasia .env.
from dotenv import load_dotenv

# Direktori root proyek digunakan sebagai acuan aman untuk file database dan .env.
BASE_DIR = Path(__file__).resolve().parent

# Muat .env dari root proyek; jangan log atau hardcode nilainya.
load_dotenv(BASE_DIR / ".env")

# Token bot Telegram. Harus diisi dengan token asli dari BotFather.
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
# Kredensial AI opsional; prompt dikirim hanya setelah pengguna memakai /ask.
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
# URL publik aplikasi, dipakai oleh scheduled task keep-alive.
BASE_URL = os.getenv("BASE_URL", "").rstrip("/")
# Lokasi SQLite. Relative path dipetakan terhadap root proyek.
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "todo.db")))
if not DB_PATH.is_absolute():
    DB_PATH = BASE_DIR / DB_PATH
# Zona waktu yang dapat dipakai aplikasi untuk penanganan waktu lokal.
TZ = os.getenv("TZ", "Asia/Jakarta")
# Tingkat log; nilainya dinormalisasi menjadi huruf kapital.
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# Konfigurasi logging global untuk seluruh modul produksi.
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
