"""Daftarkan webhook Telegram secara manual."""

import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from telegram import Bot  # noqa: E402

from config import BOT_TOKEN  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger(__name__)


async def main(base_url: str) -> int:
    """Set webhook dan cetak informasi webhook."""
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    bot = Bot(BOT_TOKEN)
    await bot.set_webhook(url=f"{base_url.rstrip('/')}/webhook/{BOT_TOKEN}")
    info = await bot.get_webhook_info()
    LOGGER.info("webhook_info=%s", info)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python scripts/set_webhook.py https://<user>.pythonanywhere.com")
    raise SystemExit(asyncio.run(main(sys.argv[1])))
