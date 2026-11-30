"""Daftarkan webhook Telegram secara manual."""

# asyncio menjalankan API Telegram melalui coroutine asynchronous.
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


async def main(base_url: str) -> int:
    """Set webhook dan cetak informasi webhook."""
    # Hentikan operasi jika token belum tersedia di .env.
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    bot = Bot(BOT_TOKEN)
    # Registrasi dilakukan manual, bukan saat Flask/WSGI mulai.
    await bot.set_webhook(url=f"{base_url.rstrip('/')}/webhook/{BOT_TOKEN}")
    # Ambil status terbaru untuk memastikan Telegram menyimpan URL yang benar.
    info = await bot.get_webhook_info()
    LOGGER.info("webhook_info=%s", info)
    return 0


if __name__ == "__main__":
    # URL base wajib diberikan agar tidak ada domain yang salah terset.
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python scripts/set_webhook.py https://<user>.pythonanywhere.com")
    raise SystemExit(asyncio.run(main(sys.argv[1])))
