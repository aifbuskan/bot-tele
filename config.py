"""Konfigurasi aplikasi bot Telegram."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
BASE_URL = os.getenv("BASE_URL", "").rstrip("/")
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "todo.db")))
if not DB_PATH.is_absolute():
    DB_PATH = BASE_DIR / DB_PATH
TZ = os.getenv("TZ", "Asia/Jakarta")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
