"""Daftarkan webhook Telegram secara manual."""

# asyncio menjalankan API Telegram melalui coroutine asynchronous.
import argparse
import asyncio

# logging menampilkan hasil webhook tanpa mencetak token rahasia secara sengaja.
import logging

# sys dibaca untuk memvalidasi argumen URL base.
import sys
from pathlib import Path

# Tentukan root proyek untuk import lokal saat script dijalankan langsung.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Bot melakukan set/get webhook dan hanya dipakai oleh CLI ini.
from telegram import Bot  # noqa: E402

# BOT_TOKEN dipakai sebagai segmen rahasia pada URL webhook.
from config import BOT_TOKEN  # noqa: E402

# Atur format log agar konsisten dengan konfigurasi aplikasi.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger(__name__)


async def main(base_url: str, drop_pending_updates: bool = False) -> int:
    """Set webhook dan cetak informasi webhook."""
    # Hentikan operasi jika token belum tersedia di .env.
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    bot = Bot(BOT_TOKEN)
    # Registrasi dilakukan manual, bukan saat Flask/WSGI mulai.
    await bot.set_webhook(
        url=f"{base_url.rstrip('/')}/webhook/{BOT_TOKEN}",
        allowed_updates=["message"],
        max_connections=5,
        drop_pending_updates=drop_pending_updates,
    )
    # Ambil status terbaru untuk memastikan Telegram menyimpan URL yang benar.
    info = await bot.get_webhook_info()
    LOGGER.info(
        "webhook_configured pending_update_count=%s max_connections=%s "
        "allowed_updates=%s drop_pending_updates=%s",
        getattr(info, "pending_update_count", None),
        getattr(info, "max_connections", None),
        getattr(info, "allowed_updates", None),
        drop_pending_updates,
    )
    pending_count = getattr(info, "pending_update_count", 0) or 0
    if pending_count:
        LOGGER.warning("webhook_has_pending_updates count=%s", pending_count)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Register the Telegram webhook manually.")
    parser.add_argument("base_url", help="HTTPS public base URL")
    parser.add_argument(
        "--drop-pending-updates",
        action="store_true",
        help="Discard queued Telegram updates when re-registering the webhook.",
    )
    arguments = parser.parse_args()
    raise SystemExit(asyncio.run(main(arguments.base_url, arguments.drop_pending_updates)))
