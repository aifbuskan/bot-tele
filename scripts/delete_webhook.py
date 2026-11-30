"""Hapus webhook Telegram secara manual."""

# asyncio menjalankan method Telegram delete_webhook secara asynchronous.
import asyncio

# logging mencatat keberhasilan penghapusan tanpa mencetak token.
import logging

# sys dan Path menyiapkan import config/database dari root proyek.
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from telegram import Bot  # noqa: E402

from config import BOT_TOKEN  # noqa: E402

LOGGER = logging.getLogger(__name__)


async def main() -> int:
    """Hapus webhook Telegram."""
    # Bot tidak dapat dibuat jika konfigurasi rahasia belum tersedia.
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    # Stop Telegram mengirim update ke URL webhook.
    await Bot(BOT_TOKEN).delete_webhook()
    LOGGER.info("webhook_deleted")
    return 0


if __name__ == "__main__":
    # Jalankan coroutine dan teruskan exit code ke shell.
    raise SystemExit(asyncio.run(main()))
